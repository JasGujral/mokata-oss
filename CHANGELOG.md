# Changelog

All notable changes to mokata are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.0.0/), and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

> **Re-baselined at 0.0.1.** mokata is published fresh at **0.0.1** as its inaugural public
> release. Earlier internal iterations (the pre-1.x and 1.x series) were a stabilizing phase and
> are intentionally collapsed into this entry — 0.0.1 is the honest starting point for an
> early-stage, fast-moving project. The detailed build history lives in the repository's internal
> build log.

## [0.0.32] — 2026-12-21

**The review window is readable and usable by keyboard, and a change opens as the whole file.**
The window has one type scale, plain words and one primary action per screen; an automated accessibility
check now runs over every screen in the browser tests; panels resize and remember their size, the terminal
can sit beside your code, and a change can be read as the full file with the diff marked in place. A spec
must now state its non-goals, the gate decides what is a test by where the file sits, and mokata reads git
output the same way whatever your git config says.

Nothing in this entry is a measured gain. The router's precision on its held-out prompts is the same as in
0.0.31; this release removed a case where the session's stage made it worse. The thirteen skill upgrades
0.0.31 kept without a measured gain were not measured again.

### ⚠ Upgrade notes
- **A spec must state its non-goals.** `spec_emit`, `spec_amend` and `mokata spec emit` refuse a spec that
  has no `non_goals` list; `[]` states that there are none. A spec already on disk keeps its bytes, and
  `mokata spec migrate` shows "non-goals: none" in the preview you approve.
- **The first MCP tool list is the core 27 of 74 tools, from 38.** A tool is core when a skill names it;
  `decompose`, `explain_commit`, `ide_sessions`, `init`, `lanes`, `reconfigure`, `sessions` and the four
  `stacks_*` tools are now loaded on request. Every tool can still be called by name, and each command that
  needs one of them tells the model to `tools_load` its group.
- **What counts as a test is decided by where the file is.** In a repository with a test folder, a file is
  a test when it is inside that folder; outside it, only the forms a runner collects beside the code count
  (`*_test.go`, `*.test.*`, `*.spec.*`, `__tests__/`). A file such as `src/test_utils.py` is now gated as
  implementation. A repository with no test folder keeps the old name patterns.
- **A session that is not bound to a run** is policed by the one run no other session owns, when there is
  exactly one; otherwise its gates are off, and mokata says so in one sentence.
- **The review window's list routes are paged.** `/api/runs`, `/api/timeline`, `/api/saved-plans` and
  `/api/sessions` answer at most 200 rows per request, with `offset`, `limit`, `total` and `next`.
- **mokata reads git output with your global and system git config set aside**, except the keys that say
  what your files mean (`safe.directory`, line endings, excludes and attributes files, long paths, symlinks,
  filter drivers and `lfs.*`). Commands that act as you (the gated merge, worktree add and remove, a pull
  request fetch) still use your config.
- **The window uses your system fonts.** The bundled fonts are gone.
- **A full disk, a read-only folder or a refused permission ends a command with one `error:` line** and exit
  code 1, not a traceback.

### Added
- **Panels resize by drag and by keyboard, and remember their size.** Every split (the side panel, the
  inspector, the Claude column, the terminal drawer) has a separator you can drag or move with the arrow
  keys; Home and End go to the limits, Enter or a double-click resets it. Sizes and the layout are kept per
  workspace, beside its open tabs.
- **Code in one split, Claude in the other.** Four layouts: files only, Claude below, Claude beside and
  Claude alone. Alt+L walks them and Alt+O moves focus between the two groups. Changing layout never
  restarts the terminal.
- **A change opens as the full file.** Review's **Full file** view shows the whole file once, with old and new
  line numbers and the changed lines marked in place; Previous and Next move between changes ("Change 2 of
  5"), and Both, Old and New choose what to show.
- **The window says what is proven in one sentence** above the diff: how many acceptance criteria are proven,
  how many are untested, and whether the gates passed. The sessions header leads with a sentence of its own,
  and the details sit behind a **Details** control.
- **What's new, once.** After an upgrade the window shows one quiet line naming the release; **Read** shows
  its entry from the Releases page and **Dismiss** keeps it hidden for that workspace.
- **Session titles.** Each session is listed by a short title taken from its first prompt; a prompt in which
  a secret was found is shown as "Prompt hidden (a secret was found)".
- **The graph has a keyboard list** of its nodes, groups and edges beside the picture.
- **Claude can open a file in the window** (`ide_open`) as a tab without taking your keyboard focus.

### Changed
- **One type scale and one spacing scale** across the window, plain words in place of internal terms
  ("Impact" for blast radius, "Follow" for join), and one filled button per screen. Unified, Split and
  Ignore whitespace are one **View** control.
- **Keyboard and screen readers.** Ctrl+\` leaves the terminal on every system and returns focus to where it
  was. Every dialog keeps focus inside it while open and returns it on close; one Escape closes one dialog.
  Every control shows the same focus ring. State indicators reach 3:1 contrast in all four themes. At 320 px
  wide every tab can still be reached. A file tab is one control: Delete closes the focused tab.
- **The health badge counts only problems that have a fix**: "2 to fix", "Health", "Health unknown" or
  "Get started".
- **Git-ignored files are hidden in the explorer**, with an **ignored** box to show them; when git cannot
  be asked, nothing is hidden and the explorer says why.
- **The routing suggestion no longer lets the session's stage pull in a weaker match.** The stage can break
  a tie but cannot make a command clear the bar.
- **The command and MCP reference pages carry no internal identifiers**, and a test keeps them so.
- **The route report counts only this repository's failed route writes**, from marks kept per repository in
  your user cache directory (see `PRIVACY.md`).
- **The cost of the hooks that run on each tool call is capped** at 250 ms on macOS (times 2 on Linux and
  Windows), and a test reds when a hook or ceiling would pass it.
- **A plain `.md` file opened in the window renders** through the one Markdown renderer; a browser test now
  checks it.

### Fixed
- **Data loss: mokata's worktree removal could delete untracked work** when your git config hid untracked files
  (`status.showUntrackedFiles=no`). The check now asks git for every untracked file whatever the config says.
- **Wrong result: your git config could change what mokata read from git.** Settings such as
  `diff.noprefix`, `diff.mnemonicPrefix`, `diff.suppressBlankEmpty` or `core.quotePath` changed the diff,
  status and file names the window and the explain bundle parsed. A file under an LFS or other filter
  driver now reads as unchanged when it is.
- **Wrong result: a file name with non-ASCII characters** was misread in session signals.
- **Wrong result: a memory store written by a newer mokata, or a file that is not a mokata store, was read
  as empty.** It is now refused by name, and its bytes are left untouched.
- **Crash: a full disk or a read-only folder printed a traceback.** It now prints one message naming the
  path and what to do.
- **Wrong result: a busy review window server was taken for a dead one** and a second one started. It is
  now reported as busy.
- **A file too large to show is refused before git reads it**, and the proof view lists it as one "too large"
  row.
- **A rewritten file keeps its permissions**, and a lock the file system cannot take gives one clear error
  instead of retrying.
- **The command palette kept the rows it drew.** A later search mode could clear rows another mode had
  drawn, and a picked suggestion could be lost on refresh.
- **A configured command shown in mokata's output can no longer carry terminal control codes** to your
  terminal.
- **An open Blame in Review closed by itself** when the page refreshed or the Viewing menu opened. It now
  stays open while the hunk is unchanged, and choosing Blame works after a refresh under the open menu.
- **A click in Review could do nothing** when an answer redrew the page while the mouse button was down.
  Redraws now wait for the button to come up.
- **The review window server keeps its error output in a `server.log` file** in its state folder instead of
  discarding it.

### Security
- **Explaining a change no longer starts a model run without your passphrase.** With no live session to
  queue into, the explain hand-off starts `claude` in a terminal only while that terminal is unlocked.
- **The code graph's build lock and the gated merge's index lock are created readable by you alone**, and a
  rewrite of a shared git index keeps its mode.
- **The check on an agent's commands that read the passphrase file reads them as the shells do**: inside
  `cmd /c`, `powershell -c`, `pwsh -c`, `-EncodedCommand` and `sh -c` wrappers, through `^` and backtick
  escapes, and with PowerShell's `-Param:value` form; a command it cannot judge is turned away. It no longer
  refuses a harmless listing of a parent folder piped to a pager, or a move into a parent folder.

### Known limitations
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

## [0.0.31] — 2026-12-08

**mokata points you to the right skill, gets a second opinion on your review, and keeps a local count of the errors its broad error handlers catch.**
A prompt can now draw one line suggesting the skill it resembles; review adds an independent pass that reads
the change against the whole code; brainstorm can draw its proposal as a page; the IDE opens those pages,
renders Markdown and Mermaid, and gets a terminal you unlock once per window session; a small change can
take a short route; the skills are twenty-five instead of thirty, with sixteen upgrades; and every broad
error handler in mokata now counts the error it caught in a local file.

Nothing in this entry is a measured gain. The sixteen skill upgrades are described by what they do. A live
comparison of results with and without each ran three times per task, too few runs to publish a gain, and
on most of its tasks both versions did equally well.

### ⚠ Upgrade notes
- **Thirty skills are now twenty-five.** `bug` is part of `debug`, `optimize` and `frontend-perf` are part of
  `performance`, `frontend-security` is part of `security`, and `shipping` is part of `ship`. `/mokata:bug`
  and `/mokata:optimize` still run, as entries into their host skill, and every earlier skill, command and
  domain name still resolves. Run `mokata setup claude` after upgrading; it removes the retired skill folders.
- **The first MCP tool list is shorter.** The protocol's `tools/list` returns the 38 core tools, not all 74.
  `tools_load` adds a group, or all, and sends the list-changed notice; every tool stays callable whether or
  not it is listed.
- **The docs site is 50 pages, from 63.** Pages were merged into the page that now holds their text, and the
  old addresses redirect. The Complete Guide and the PDF built from it are gone, and the PDF's address no
  longer answers.
- **Two defaults are on.** The routing suggestion (`settings.route.hint`) and the whole-code review pass
  (`settings.review.whole_code`); set either to `off` to turn it off.
- **The IDE terminal asks for the passphrase once per window session**, not at every open and reload as in
  0.0.30, and locks again after 10 minutes without typing. An agent and a view-only pairing link still
  cannot open it.

### Added
- **A one-line routing suggestion.** At a session's first prompt, or when the stage changes, the prompt hook
  may print `mokata: this looks like …`, naming the skill or command the prompt resembles. It only suggests:
  it never starts anything, never answers a `/` command, never repeats a command within a session, and stays
  silent unless one command is a clear match. `settings.route.hint` turns it off. `suggest` with free text uses
  the same router; when nothing is a clear match it says so and names the two nearest commands and what
  separates them.
- **`mokata --help` opens with a start-here list** (`setup`, `tour`, `brainstorm`, `status`, `doctor`, `ide`,
  `memory`, `update`), then lists every command once in nine groups; commands that overlap say which to use
  when. The README and the command reference are generated from the same catalog, and a test fails when they
  differ.
- **Sixteen skill upgrades, each one commit that reverts alone.** Develop, debug and ship check before they
  claim done, and a test is only red when it fails for the reason you expect. Review gains a mode for receiving
  review comments, a silent-failure audit, a test-quality pass, and a pass that reads the finished feature
  against the whole spec. Spec gains a plan of files, interfaces and one checkable step per task (an empty or
  "TBD" step is refused), a check for duplicate and ambiguous requirements before develop, non-goals recorded
  as deferred scope, and a change form: a criterion can be `added`, `modified` or `removed`, a replaced
  criterion stops binding once the change lands, and an older spec is never edited. Brainstorm audits the
  assumptions a plan makes about existing code. Debug traces a wrong value back to where it is born.
  Review and ship never count "not verified" as a pass. A parallel run's subagents end with `done`,
  `done-with-concerns`, `needs-context` or `blocked`. Onboard maps the code before it asks for rules.
  Skill-author pressure-tests a discipline skill.
- **A page for a brainstorm proposal.** After the approaches and before you approve one, brainstorm offers
  once to draw the proposal: the parts it touches, the flow, the user paths, edge cases, risks and tests, each
  row marked `derived` from your code or `proposed`. The spec's completeness check then stays red until every
  item on the approved page is covered by a criterion or deferred.
- **An independent whole-code pass in review.** After the two review passes, a read-only reviewer reads the
  change against facts from the whole code (callers, sibling code). Its findings are graded High, Medium or Low
  on a review page; High and Medium fail the review, and a verdict cannot pass over one. `ship` shows one line:
  `different model`, `same model`, not observed, not run or off. `settings.review.whole_code` controls it.
- **The IDE opens the pages and renders Markdown.** A session's timeline offers **Open page** for its
  brainstorm and review pages, and Review, Proof lists the run's. Markdown renders in the window
  (tables, highlighted code, links), and Mermaid diagrams render in a sandboxed frame loaded only when a page
  has one. The terminal opens from the top bar or one keystroke in the repository root, up to four tabs.
- **A small-change route.** A spec with at most 3 existing implementation files, 3 criteria, 1 task and 40
  changed lines may skip brainstorm (`mokata spec emit --small`, or `route: "small"` on `spec_emit`). mokata
  measures the run's own tree against its base at review, ship and merge and refuses a change that is not
  small; at most 3 small specs per branch since its last standard spec, and the count is shown at each choice.
  Widening a small spec by amending it with `route: "standard"` leaves the route. `small-route` is the
  seventeenth backed gate; it adds refusals and changes no other gate's decision.
- **A finished run stays finished.** Each finish is kept as its own record, `mokata progress finish --idle-days N`
  proposes retiring idle runs (you approve it with your passphrase; their files stay and a run can be resumed),
  and the playbook finishes its own run. Route choices are recorded by name; `mokata audit --routes` reports them, and the IDE's
  command palette suggests commands for what you type.
- **Every error a broad error handler in mokata catches and carries on from is counted locally.** A line holds the error's type and
  where it was caught, never its message, and the files are in your user cache directory (see `PRIVACY.md`).
  A process killed before it exits loses its counts.

### Changed
- **The skills are twenty-five** (see the upgrade notes). Skills load their shared text once.
- **Help text, skills, templates and the IDE no longer show internal stage and row identifiers.**
- **The test suite reads only the files a release ships or git tracks** through one door, and it fails when a
  test walks the tree another way; the 64 MiB secret-guard test is graded against the hook's own limits; a
  call-hierarchy browser test no longer depends on the order a language server answers in.
- **The IDE terminal's unlock** is held by the server for the window session and re-locks after 10 idle
  minutes (see the upgrade notes).

### Fixed
- **Wrong result: a cached next-step hint that depended on a path being absent** (the graph index, for
  example) **is dropped once the path appears.** The hint derivation now records every repository path it
  checks, and the cache re-checks each.

### Security
- **The IDE terminal's unlock is a server-side grant** tied to the window session and an HttpOnly,
  same-site cookie for the terminal routes; a dead grant never comes back, and an agent or a view-only
  pairing link still cannot open it. `docs/security.md` states the remaining risk.
- **Mermaid diagrams render in an opaque sandboxed frame**, apart from the window's own page.
- **The brainstorm and review page store is guarded like any other record mokata owns**: a forged or deleted
  page record cannot shrink the set of items a spec must cover.

### Known limitations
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
- **Windows: the refusal of an agent's read of the passphrase file is a text match.** It does not see a
  `cmd /c` or `powershell -c` wrapper around a reader, a `findstr /s /d:` that names a parent folder of the
  file, a PowerShell `-Param:value` form with a wildcard path, 8.3 short names, or a path built in a variable.
  It can also refuse a harmless listing of a parent folder piped to `cat`, `type` or `more`. On macOS and
  Linux a PowerShell copy or archive of a parent folder (`Copy-Item -Recurse`, `Compress-Archive`) is not
  seen. The file holds only a slow hash; the passphrase's length and the cost of each guess stand behind it.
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
- **Review window.** The image pixel difference is shown but feeds no gate. Some controls show
  the browser's default focus ring instead of mokata's, and the editor tabs have no arrow-key
  movement. A table count that fails with no reason prints `not counted: undefined`.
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
- **Asking the review window to explain a change starts a model run without the passphrase.** A paired
  window (including a view-only one) can start the `claude` run behind it. Nobody can type into that run, so
  it can do only what your Claude Code settings let a session do without asking, and it spends your model
  tokens.
- **An unlocked IDE terminal is a shell the gates do not see.** After you type the passphrase it stays
  unlocked until you press Lock or type nothing for 10 minutes; typing at least once every 10 minutes keeps
  it unlocked with no upper limit. While it is unlocked, an agent driving your browser, or another process
  running as you, can use it. Browsers do not keep the unlock cookie apart per port.
- **The first MCP tool list is the core 38 of 74 tools.** A client that ignores the list-changed notice
  sees only those until it calls `tools_load`; every tool can still be called by name.
- **The routing suggestion is a word-matching guess.** It can name the wrong command, and it says nothing
  when no command is a clear match. It only suggests; set `settings.route.hint` to `off` to silence it.
- **The skill upgrades are not shown to improve results.** A live comparison with and without each upgrade
  ran three times per task: too few runs to publish a gain, and on most of its tasks both versions did
  equally well. The change that loads the skills' shared text once could not be compared.
- **The small route can refuse a small change.** It refuses when it cannot find the run's own tree or the
  branch's base, when the change touches the files that enforce mokata's gates, and after three small specs
  on a branch since the last standard one; two branches cut from the same commit share that count.
- **Caught errors are counted, not shown.** The count files are local; only `mokata audit --routes` (and the `audit`
  tool's `routes` option) reads them, to say how many event writes failed.
  The helper `mokata update` runs outside the package records none, and a process killed before it exits
  (a hook stopped at its timeout) loses its counts.
- **The independent review pass can run on the same model as the work.** It uses a different model family
  when one is available; otherwise it runs anyway and `ship` says "same model". Its High and Medium
  findings fail the review; `settings.review.whole_code` set to `off` skips it.
- **A brainstorm page is bounded.** It follows calls to a fixed depth and count; where a bound is hit the
  page says `truncated`. A saved page whose record is missing or unreadable is listed as "unreadable,
  regenerate" and never opened.
- **Non-goals are asked for, not required.** The spec skill tells the model to record them as deferred
  items; `spec_emit` accepts a spec that has none.

## [0.0.30] — 2026-11-28

**An agent cannot approve its own work, a hook that is down says so, and setup ends in a real result.**
Approvals now rest on a passphrase you set once; a test counts as failing only when mokata ran it and
saw it fail; a state file that cannot be read is no longer written over; a hook that cannot run says so
at every session start; the secret guard never lets a write through because it could not scan; setup
shows its plan, then runs the tour on your own repository; the IDE's pairing token is out of the command
line; and the Releases page lists only the major changes of each release.

The docs now say what mokata does, no more. Which writes wait for your approval, which are recorded
directly and which commands ask at a terminal is now written once, on one generated page of the security
docs, from what the code does; the briefing, the help text, the skills and the README point to it, and a
test fails when the text and the code differ.

### ⚠ Upgrade notes
- **Approvals need a passphrase.** `mokata approve`, `mokata approve --reject`, `gate override`,
  `progress test-run`, a trusted `config set` key and the config wizard ask for an approval passphrase
  that you set once with `mokata approve --set-passphrase`. You type it with echo off at a real terminal,
  or into the masked field of the IDE's approval card. Five wrong answers lock every approval for 15
  minutes, then longer, up to 24 hours. The `--yes` and `--actor` flags are removed from these commands,
  and the in-chat MCP `approve` tool is deleted. An agent's shell is refused for these commands.
- **A failing test counts only when mokata ran it.** The gate opens on a failure that mokata observed
  by running the test; a failure typed into a record no longer opens it. From an agent, the route is
  MCP `baseline` with the test ids.
- **Claude Code 2.1.295 or newer is required** (it was 2.1.198). The secret guard now uses the hook
  setting that stops a write when the guard itself fails, and that setting needs 2.1.295.
- **The IDE takes no `--token`.** The review window is paired through a one-time page that only you can
  read; a pairing link gives a view-only window, and the embedded terminal opens only after you type the
  approval passphrase in the window, each time a terminal is opened and after a page reload.
- **Setup no longer builds the meaning-search index or the code graph while you wait.** The graph build
  starts in the background; semantic search is built from the IDE by a click that shows its cost.
- **The changelog page of the docs site is replaced by the Releases page** (`docs/releases.md`).

### Added
- **An approval passphrase** (see the upgrade notes). Approvals, gate overrides, trusted settings and the
  IDE's approval card ask for it.
- **A hook that is down says so.** Every session start names each mokata hook that could not run, to you
  and to the model, until that hook runs again; `mokata doctor` and the CLI route's status line say it too.
  While mokata is still installing on first run, the session start says "installing", not "broken".
- **The secret guard always ends in one of three answers**: it scanned and allowed, it blocked, or it asked
  you. When it could not scan, it asks in the permission modes where Claude Code shows the question and
  blocks in every other mode, saying how to switch.
- **A state file that cannot be read is never written over.** An update to a file mokata cannot read stops
  with the path, the reason and the fix; a file no gate reads is moved aside and reported. `mokata doctor`
  lists unreadable keys and `mokata doctor --fix` moves them aside.
- **First run.** On the plugin route, `/mokata:setup` shows one plan and applies it on one approval; the tour
  runs on your repository and reports real callers and a recall from your own store; the degraded messages
  built on the new fix door name one fix with its cost. `mokata unsetup claude` removes only what setup recorded adding, keeps a value
  of yours that differs from mokata's, and lists what it left behind with its size and one removal command.
- **Setup's last line is a result you can read:** `mokata-setup-wiring: ok` or `mokata-setup-wiring: incomplete`,
  decided from the wiring rows alone, so the tour's demo of a blocked write cannot turn it into a failure.
- **One trust page.** `docs/security.md` has a section, "What mokata enforces, and what it doesn't", generated from
  the code: which MCP tools stage a proposal, which tools and commands write directly, which commands ask,
  what leaves the machine and what the hooks enforce.
- **A Releases page** (`docs/releases.md`): the major changes of each release in a fixed short shape,
  checked by `mokata release-notes-check`. The GitHub release body is that entry.
- **A committed spec can be amended in a fresh clone** (`mokata spec amend --file`), and `mokata ci-check`
  reads the repository's tests once for all committed specs.
- **`git-control` is the sixteenth backed gate**, counted and listed wherever gates are.

### Changed
- **Docs, help text, skills and the briefing no longer promise that every write is gated.** They say what the
  code does (see Known limitations). `explain_save` is no longer marked read-only, `recall` and
  `consolidate_proposals` say they write their own state, and the VS Code extension and the Homebrew
  description no longer call themselves read-only or "human-gated".
- **The paired IDE window lands with keyboard focus on its first landmark** instead of the page body.
- **The IDE's Health view shows one broken `config` row when the manifest cannot be read**, instead of
  failing the whole view.
- **The prompt hook loads fewer modules**, which makes it faster on every prompt.
- **Releases are checked against CodeQL** by `release.sh`: a red or missing CodeQL check on the release
  pull request refuses the cut. The baseline check reports and does not refuse until it is armed.

### Fixed
- **Security: the IDE pairing token is out of the command line**, the browser's address-bar history, the
  model's context and any cookie another program on 127.0.0.1 could replay. The 0.0.29 notes promised this fix for
  0.0.30 (`IDE-PAIR-TOKEN-IN-ARGV`); it is delivered here.
- **Security: a test result is no longer evidence if the test or its config files changed while it ran.**
- **Security: a destination you name is refused when it is mokata's own manifest or settings**, in any letter
  case, including a hard link or a symlink swapped in after the check (`vault pull --dest`, `plan export --to`,
  docsync).
- **Security: IDE reads of repository files cannot be redirected by a symlink or a swap**, and the remaining
  path comparisons by string now use the same file-identity check.
- **Security: a secret split across lines by `+`, a backslash or adjacent strings is blocked** and redacted
  on every line it spans (up to two blank or comment lines between the pieces).
- **Wrong result: a write whose path contains macOS's own random temp-folder name is no longer blocked as a
  secret**; a real key in the same place still is.

### Security
- The approval passphrase is stored only as a scrypt hash in an owner-only file; the agent's tools refuse to
  read it; a command that names a way to approve is refused early with a message that says why. On Windows the
  refusal also sees the Windows spellings of the file's path (`%APPDATA%`, `$env:APPDATA`, `C:/...`, `\\?\C:\...`,
  `\\localhost\c$\...`, any letter case) and the commands that copy, pack, search or print a folder
  (`robocopy`, `xcopy`, `findstr /s`, `Copy-Item -Recurse`, `Compress-Archive`, `Get-Content`, `type`).

### Known limitations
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
- **Windows: the refusal of an agent's read of the passphrase file is a text match.** It does not see a
  `cmd /c` or `powershell -c` wrapper around a reader, a `findstr /s /d:` that names a parent folder of the
  file, a PowerShell `-Param:value` form with a wildcard path, 8.3 short names, or a path built in a variable.
  It can also refuse a harmless listing of a parent folder piped to `cat`, `type` or `more`. On macOS and
  Linux a PowerShell copy or archive of a parent folder (`Copy-Item -Recurse`, `Compress-Archive`) is not
  seen. The file holds only a slow hash; the passphrase's length and the cost of each guess stand behind it.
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
- **Review window.** The image pixel difference is shown but feeds no gate. About 51 controls show
  the browser's default focus ring instead of mokata's, and the editor tabs have no arrow-key
  movement. A table count that fails with no reason prints `not counted: undefined`.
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

## [0.0.29] — 2026-11-18

**Cancel means stopped, and long suites finish.** Cancelling an MCP call or pressing Ctrl-C now
ends the whole process tree the call started, on Linux, macOS and Windows; a long test suite over
MCP is no longer killed by the reply budget and says how far it got; Callees come from the code
graph when no language server runs; TypeScript ripple and code search are much faster on large
repositories; hooks are lighter; file access is decided by what is on disk, not by how a path is
spelled; and full mode either finishes or names the one command left.

### ⚠ Upgrade notes
- **Windows: some status-line, baseline and test-runner commands are now refused.** A `statusLine`
  or `settings.baseline` command line that uses `%VAR%` or `!VAR!` expansion, `^`, a parenthesised
  group, `call`, `start`, `if` or `for`, or that names a command host (`cmd`, `powershell`, `pwsh`,
  `wsl`, a script host) as the program, is refused instead of run. Every program in the line must
  resolve from PATH. The refusal names the line, the reason and the fix (write the expanded absolute
  path; call a script through its interpreter's full path), and `mokata doctor` lists every refused
  line. A test runner set to `cmd.exe` or `powershell.exe` is refused the same way.
- **MCP `baseline` no longer has a wall-clock limit.** It ends on silence
  (`settings.baseline.silence_seconds`, default 600; `0` means never), on its output bound, or on
  cancel. `settings.mcp.test_timeout_seconds` is no longer read, and `mokata doctor` says so.
- **`mokata doctor --fix` has no `--yes`.** It prints a plan and acts only on a typed yes at a real
  terminal; an agent's shell is refused.
- **The spec checks in the merge gate have no age limit any more.** They are valid while the
  decisions they read are unchanged; a decision recorded, edited or retired after they ran makes
  them stale at any age. `review.verdict_max_age_hours` now governs review only.

### Added
- **Callees from the code graph.** Without a trusted language server, Find Usages answers both
  Callers and Callees from the code graph, labelled as such. The 0.0.28 notes scheduled this for
  0.0.29; it ships here.
- **Long suites over MCP report progress.** While a suite runs, the answer says `running` with
  numeric progress. Output that grows counts as life, including a suite piped through `tail`.
  Runaway output is bounded on disk, and the end is named: silence, the output bound, or cancel.
  The hint names the way out and the repository's setting.
- **`mokata doctor --fix` is a gated plan.** It rotates the hook token, rewrites every copy, stops
  the IDE only after proving that process owns its listener, resets IDE trust and writes one ledger
  record. The app's Terminal panel counts as a human shell.
- **A different user-scope and project-scope MCP registration is reported** as `SCOPE SHADOW`,
  with the command that removes the user one.

### Changed
- **Cancel really stops.** Cancelling an MCP call, or pressing Ctrl-C on the command line, ends the
  whole process tree the call started: test runners, their workers and grandchildren, on Linux,
  macOS and Windows. A second Ctrl-C escalates. If the MCP server itself is killed (SIGKILL, out of
  memory, a crash), the processes it started are ended too (POSIX; on Windows the job already ends
  them). Helper commands (the self-updater, `claude --version`, the code graph's command line, a
  domain gate's own tool) now run through the same held process tree.
- **A cancelled write is collected, never run twice.** A write tool that is cancelled and called
  again returns the result it already produced. Results are kept until delivered (at most 256; an
  evicted one still answers "already ran" for 7 days). A running suite called again from a changed
  working tree is not joined to the old run.
- **Faster graph and IDE at scale.** TypeScript impact (ripple) on a large repository: the first
  page went from about 201 s to about 1.1 s. Rows the fast pass could match only by name are shown
  as *pending*, never as resolved. The first code-search hit went from about 1.64 s to about
  0.58 s, and the code index is built once even when several callers ask at the same time. Citing a
  selection in Unified view now visits only the selected rows.
- **Lighter hooks.** On macOS the prompt hook reads the process table in-process instead of running
  `ps`: about 43 ms less per prompt. The resume answer is served from the store while every fact it
  read is unchanged: about 106 ms less on `/clear` and 38 ms on `/compact`, at an 8 MiB progress
  log. Hook time limits now come from measured data per hook kind; they were measured on macOS, and
  other systems use the macOS limit times 2.
- **One user-cache rule** for the Python, sh and cmd hook launchers. A relative `XDG_CACHE_HOME`
  (or no usable base) writes no bytecode anywhere, and stale bytecode is pruned from mokata's own
  user cache only.
- **Full mode finishes, or names the one command left (#86).** `mokata setup` in full mode ends
  either "everything wired" or "wired — one command left", with exactly that install line for your
  installer. `mokata init --profile full` shows the embedder setting it will switch on and
  downloads nothing. The embedding model is fetched only with your consent: from the approved plan
  of `setup --mode`, or the IDE's fetch button. Read-only commands never load it. The setup plan
  states the download, the index builds, the setting and the pin up front.
- **`code-review-graph` is pinned to `2.4.0`** in the full install and the setup offer, and `mcp`
  stays below 2 on every install route, so installing the code graph no longer breaks `mokata-mcp`.
- **Every command hint matches how you installed mokata.** Hints name `/mokata:<name>` on the
  plugin route and the bare `/<name>` on the command-line route when that command file is mokata's.
  This covers every message mokata prints, the IDE pages and the skill text. Commands given no
  repository root resolve it from the working directory.
- **`session_save` says what landed.** It records the approach first and reports whether your
  approval was saved. If nothing was saved, it names the cause and the one remedy that fits. A save
  it cannot read back is never reported as "nothing to save": the command line says what is lost
  and exits 1, MCP returns `empty: null`, and `session push --save-first` refuses.
- **Gates that block on a missing red test name the way to record one.**
- **Language servers:** with a trusted pyright, call hierarchy now works through mokata (it never
  answered before). A server that stops answering a call-hierarchy question ends in a named NOT RUN
  instead of a silent wait. pnpm and yarn global language servers are trusted only when the binary
  really lives in the global directory that package manager reports and that directory belongs to
  you; nothing is read from `npm_config_*`.
- **`mokata index`** indexes `.pyi` files and Python files in any letter case, and its skipped
  count names TypeScript separately.
- For contributors: the test suite runs green inside the Claude desktop app's terminal (host `GIT_*`
  settings, the terminal's stdin and process-wide state a test leaves behind no longer reach other
  tests); `mutate.sh` grades correctly on Windows; `real-crg.yml` runs weekly with the real code
  graph at its pinned version, and `real-lsp.yml` runs real language servers.

### Fixed
- **Windows: a baseline command can no longer be found in the repository folder.** Its first word,
  and every command in a `&`, `&&`, `|` or `||` chain, is resolved from PATH, read by cmd's own token
  rules; control characters are refused by name.
- **A `NUL` byte in a baseline command** is reported NOT RUN instead of stopping with an error.
- Plain `mokata doctor` names a refused IDE record instead of failing with a traceback.
- A refused `git config --global` or `--system` `core.hooksPath` names the file git would really
  write, and is gated outside a repository too.
- A relative `XDG_CACHE_HOME` no longer makes the hooks write bytecode into your project.
- `mokata unsetup` leaves empty files empty and keeps your JSON layout in most files (see Known
  limitations).
- One command hint that named no command (`mokata uninstall`) now names `mokata reset`.

### Security
- **File access is decided by what is on disk, not by how a path is spelled.** Reads and writes held
  open by descriptor cannot be redirected by a symlink, a rename or `mv .git` made while they run;
  the path-swap race of 0.0.28 is closed for the IDE's contained file reads. Every containment check
  goes through one place. An unknown identity refuses; an absent path is not "unknown".
- **`mokata doctor --fix` rotates a weak hook token** instead of only re-protecting the file, so
  anything that read the old token no longer holds a valid one.
- **Project tag names are no longer mistaken for secrets** and stripped. A refused record is named,
  not shown as absent.
- **Windows MCP:** git and ssh never prompt for credentials under MCP (`GCM_INTERACTIVE=never`,
  `SSH_ASKPASS` dropped), and the MCP tool reference says so.
- **Disclosed:** the IDE pairing token travels on the launcher's command line, so another account on
  the same machine can see it with `ps` on macOS and Linux (see `docs/security.md` and Re-scheduled).

### Re-scheduled
- **The IDE pairing token off the command line** — the token will stop travelling in the launcher's
  command line, where another account on the same machine can read it with `ps`.
  Scheduled for **0.0.30** (tracked as `IDE-PAIR-TOKEN-IN-ARGV`).
  Until then, on a shared machine close the IDE when you are not using it.

### Known limitations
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
  disk reports as yours is accepted, and the files are only as private as the disk. The IDE's
  pairing token is passed on the command line, where other processes, including those of another
  account on macOS and Linux, can see it (see Re-scheduled). Files under `.mokata/runs/` are written
  with your normal file permissions (your umask); they hold run state, not tokens. ReFS file ids,
  UNC and NFS spellings of a repository path, and Windows reparse points at file creation are not
  verified (no test machine).
- **Containment.** A linked worktree's or submodule's git directory outside the repository is
  judged a moment later than the repository's own stores, so a swap at exactly that moment can still
  be seen. Bind mounts inside the repository, and a hard link inside it to a file outside, are that
  file; mokata cannot tell them apart. Some IDE file reads do not yet go through the contained opener.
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
- **Review window.** The image pixel difference is shown but feeds no gate. About 51 controls show
  the browser's default focus ring instead of mokata's, and the editor tabs have no arrow-key
  movement. A table count that fails with no reason prints `not counted: undefined`.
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
  FAT, exFAT or some SMB shares. **An agent with a shell can approve its own proposal with
  `mokata approve <id> --yes`**: the gate makes the write visible, it does not stop an agent that has
  Bash. Writes to `.gitattributes`, `.git/info/attributes` and `.gitmodules` are not gated, nor are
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

## [0.0.28] — 2026-11-12

**Fewer hangs, fewer leaks, and Windows behaves.** Test, merge, baseline and language-server
processes on Windows are now held and ended as a whole; the MCP server no longer stalls and checks
every call before it runs; the files that hold tokens and trust are private from the first instant
on every OS; private keys with a damaged header are still redacted; a test proof is bound to the
file that ran; the gated merge also needs the spec checks; and Find Usages gains Callers and Callees
from a language server.

### ⚠ Upgrade notes
- **MCP callers: the `approve`, `confirm` and `mtype` arguments are gone.** Consent is the
  `proposal_id` alone: call the write again with the `proposal_id` a human approved.
  `review_record` takes `outcome="passed"` or `outcome="failed"`.
- **MCP calls are now checked before they run.** An argument name the tool does not know, a missing
  required argument, or a value outside the allowed set is refused with a reply that names the fix
  (the closest accepted name, or the accepted values). Before, an unknown name was silently dropped.
- **Test proofs recorded before 0.0.28 must be re-run** (red, then green) to prove again. The Proof
  screen says so instead of guessing.
- **`mokata baseline` has a new state, NOT RUN.** A suite that timed out, could not start, or could
  not be held is NOT RUN (the command exits 1; the MCP tool returns `ok: false`), never "failing" and never "no command".
- **`mokata worktree merge` now also needs the spec checks** (spec awareness and spec drift) to have
  run on the session's worktree at its head. A stale, missing or failing result blocks the merge.
- **The Language panel no longer lists references.** References live in Find Usages, next to the
  new Callers and Callees tabs.

### Added
- **Callers and Callees from a language server.** Find Usages now has three tabs: Usages, Callers
  and Callees, each a tree you can expand, answered by the language server once you trust the
  workspace; without a server, callers come from the code graph. "Find Callers" and "Find Callees"
  are in the command palette and the Code right-click menu. This is the call hierarchy that the
  0.0.27 notes moved to 0.0.28, now shipped.
- **`mokata mcp docs`** renders a reference page of every MCP tool, generated from the tools
  themselves.
- **`mokata doctor` reports the IDE server, bridge and trust records and `settings.local.json`**, and `mokata doctor --fix` re-protects your own weak
  ones (it never touches a file someone else owns). `mokata doctor --plugin` names a plugin pin that
  does not resolve yet, and how to fix it.
- **`mokata worktree test`** and the IDE's Run suite run the suite and the spec checks as one job.
  Cancel in the IDE stops it and records nothing; Ctrl-C on the command line cancels it at the next
  checkpoint (see Known limitations).

### Changed
- **Windows: one place starts every held process.** Test re-runs, the gated merge's full suite,
  `mokata baseline`, the status-line wrapper, the code-graph version probe and the language server
  start through it. On Windows each runs inside a job that is ended as a whole, so a leftover
  grandchild can no longer keep a run going or hold a worktree open. If Windows will not let mokata
  hold the process tree, mokata refuses to run it and says why; it never runs it unheld.
- **Stricter runner choice on Windows:** a test runner inside your repository is never picked up from
  PATH by name; `.cmd`, `.bat` and script runners, device names and stream names are refused before
  anything runs; a language server installed only as a `.cmd` shim is named with a hint instead of
  "not on PATH".
- **Every MCP tool parameter is described, typed and marked required** where it is required, so a
  model's first call is usually right. A repository that is not set up yet gets one clear reply
  naming `mokata init`.
- **The gated merge records "nothing to check".** When the spec checks have nothing to grade, the
  merge is allowed and the approval and merge commit say NOT CHECKED.
- **The "where you left off" line** at the start of a session is the same next step `mokata suggest`
  and the IDE show, computed one way, and stays within its time budget on a large progress log.
- **Hooks are faster inside Claude Code.** Claude Code starts its processes with Python's bytecode
  cache turned off, so every hook recompiled mokata on each run. The hook launchers now keep compiled
  bytecode in mokata's own folder in your user cache (`$XDG_CACHE_HOME/mokata/pycache`, or
  `~/.cache/mokata/pycache`; on Windows `%USERPROFILE%\.cache\mokata\pycache` when `XDG_CACHE_HOME`
  is not set), never beside the installed code. If that folder cannot be written, hooks still run,
  uncached.
- The IDE's end-to-end flows run in Firefox as well as Chromium on every change. About 70 stale or
  duplicate tests were removed, each checked first for lost coverage.

### Fixed
- **The MCP server no longer hangs** when a child process reads its input, when many slow calls are
  in flight, or when the client does not read its log output.
- **Review window (`mokata ide`):** a table count that cannot finish says why from the first paint,
  and Retry in the Jobs drawer lands the count back in the open table; the Review panel says "not
  run" and "cancelled" instead of calling a partly run or cancelled suite FAILED; copy and cite in
  Split view follow the selection exactly (including a drag that starts in a gap row), in Firefox as
  well as Chromium, and stay fast on hunks of thousands of rows; the quick-open list no longer
  changes under your pointer; and the IDE no longer deadlocks on its first requests.
- **A language server's malformed answer is skipped and counted;** the good results stay. A reply
  larger than 32 MiB ends the server with that reason, and the reason is no longer overwritten by
  "exited".
- **macOS with the system SQLite:** a freshly rebuilt code graph could be reported as incomplete,
  because the system library refuses a read-only open of a database whose side files were removed.
  mokata's read-only checks now open such a database without creating or changing any file.
- **Windows:** a test command spelled with a trailing dot (`run.cmd.`) is read as Windows reads it
  and refused, instead of being run and recorded as failed. The gated merge's suite is now held like
  every other run.
- The code graph's client closes its pipes when a session ends.

### Security
- **Files that hold tokens and trust are private from the first instant** on Windows, macOS and
  Linux: the IDE server and bridge records, the trust record, the usages spill, the reviews store and
  `.claude/settings.local.json`. They are checked again when read; a planted or weak copy is not
  trusted, and a named pipe in its place no longer hangs mokata. On a disk that cannot hold
  permissions (FAT, exFAT, some network mounts) mokata still works, and `mokata doctor` says the files
  are only as private as the disk.
- **A PATH entry that points into your repository in another letter case** no longer lets a planted
  tool run on macOS. One file typed three ways is one record.
- **Private keys with a damaged header are still redacted.** A key whose `BEGIN` line is mangled
  (missing or odd dashes, a cut word, look-alike characters, a marker split across string pieces or
  lines, a base64-wrapped key) is now redacted from the context the IDE sends to a session, from Copy
  with Context, and from grounded explanations. A key body with no header at all is recognised by its
  structure. One detector serves every place that redacts or blocks. A doubtful marker in prose (for
  example documentation that quotes one) can be recorded as reviewed; a real key cannot. `.ppk` files
  are treated as sensitive.
- **A test proof is bound to the file that ran.** Re-pointing a symlink at another file, even a
  byte-identical one, no longer keeps the proof; links outside the repository, dangling links and
  links at HEAD never prove.

### Re-scheduled
- **Callees without a language server** — the Callees tab will fall back to the code graph when no
  language server is running, as Callers already does.
  Scheduled for **0.0.29** (tracked as `LSP-CALLS-GRAPH-CALLEES`).
  Until then the Callees tab needs a trusted language server.

### Known limitations
- **Windows test runs.** A test command that resolves only to a batch file (`mvn.cmd`, `gradlew.bat`,
  an explicit `.cmd`/`.bat`, or one spelled with a trailing dot such as `run.cmd.`) cannot be run by
  mokata: it is refused before anything starts, the IDE re-run is disabled and the gated merge is not
  possible for that project, because the merge needs mokata's own suite result and merge-override
  does not substitute for it. Set the test command to a real executable (for example
  `node <runner.js>`), or merge that project from macOS, Linux or WSL. A test runner set explicitly
  to `cmd.exe` or `powershell.exe` is a real program and still runs, and a baseline command's first
  word can be found in the repository folder by `cmd.exe`.
- **Windows helper commands are not yet held.** The self-updater, `claude --version`,
  `mokata --version` during install, the code graph's command line and a domain gate's own tool do
  not yet run through the held process tree, so a timeout there can wait on a leftover child.
- **Ctrl-C in `mokata worktree test`.** Ctrl-C cancels at the next checkpoint, not at once: a second
  Ctrl-C does nothing until then, and one that arrives after the last checkpoint is ignored, so the
  command finishes and records its result. Cancel in the IDE stops it immediately.
- **Spec checks in the merge gate.** A decision recorded after the spec checks ran (within their
  24-hour window) is not part of their verdict; re-run them before merging. Setting
  `review.verdict_max_age_hours` to 0 or less turns the age limit off.
- **`mokata baseline`.** A test command containing a NUL byte stops with an error instead of
  reporting NOT RUN.
- **MCP.** Cancelling a long `ci_check` from an MCP client does not stop its work; Ctrl-C on the
  command line and Cancel in the IDE do. The MCP server clears `GIT_ASKPASS`, so an https credential
  that comes only from an askpass helper (for example VS Code's) is not used by `vault_push` or
  `worktree_merge`; on Windows the variable is unset rather than empty, so a helper may still be
  asked. The `remember` tool reports a bad date in an intention (for example month 13) as "an
  intention needs a due condition" rather than as a bad date.
- **Plugin route:** for a short time during a release the marketplace can offer a version that PyPI
  does not serve yet. `mokata doctor --plugin` says so; wait and retry.
- **File privacy.** `mokata doctor --fix` re-protects a token file that was readable but keeps the
  same token; anything that read it before still has it. On a disk without access control (FAT,
  exFAT, some network mounts) a file the disk reports as yours is accepted, and the files are only as
  private as the disk. The IDE's pairing token is passed on the command line, where other processes
  of the same user can see it. Files under `.mokata/runs/` are now written with your normal file
  permissions (your umask), not owner-only as before; they hold run state, not tokens.
- **Hook bytecode cache.** A relative `XDG_CACHE_HOME` makes the hooks write their compiled bytecode
  under the current folder, which is usually your project; set it to an absolute path or leave it
  unset. The first hook after an install or upgrade pays a one-time compile, and the caches of older
  versions are not cleaned up.
- **Redaction.** In rare shapes a few bytes of a private key's last line can be left (a 1-3
  character last line, a key written with two different comment styles, a line split around a
  variable), and one line right after a key with no header can be hidden as well. PGP and PKCS#12
  bodies are caught by their marker or file suffix only.
- **Proof.** On Windows, a symlink written with `/` and `..` never proves, and a test reached through
  a junction never proves at HEAD. Hard links and bind mounts are the same bytes under two names;
  mokata cannot tell them apart.
- **Callers and Callees.** Without a language server the Callees tab is empty. The first answer in a
  repository that holds a very large Python file can take a while as the code graph indexes it (it
  shows progress and can be cancelled).
- **Review window.** Citing a selection in Unified view walks the whole table, so it slows down on
  very large diffs. The image pixel difference is shown but feeds no gate.
- **Command hints.** Some messages from the command line suggest commands that do not exist
  (`mokata uninstall`, `mokata upgrade`, `mokata ship`, `mokata team init --vector`). Other
  commands that mokata prints still use the plugin form `/mokata:<name>` (`mokata suggest`, hints,
  skill text, the IDE's empty Sessions screen); after `mokata init` type `/<name>` instead (or
  `/mokata-<name>` for review, init, doctor, resume and bug).
- **`mokata index` is Python only.** Impact and blast radius from it do not cover Go, TypeScript,
  Rust or Java; the command says so. The skipped count covers only javascript, go, rust and java,
  and `.pyi` / `.PY` files are counted as skipped.
- **Very large TypeScript repositories are slow to ripple:** about 74 seconds for a function with
  391 callers in a 15M-line tree (a visible job with Cancel); the first search hit takes about 2.2
  seconds. Measured for 0.0.27; not re-measured for this release.
- **The `.git/hooks` and `.git/config` gate has limits.** It does not see a computed `cd`
  (`cd "$D"`, `cd -`, `popd`), Bash mokata cannot parse (variables, `eval`, heredoc-fed
  interpreters, `find -exec`, `xargs`), or commands that change config as a side effect
  (`git remote add`, `git push -u`, `git branch -u`); a hard link to `.git/config` is not seen on
  FAT, exFAT or some SMB shares. **An agent with a shell can approve its own proposal with
  `mokata approve <id> --yes`**: the gate makes the write visible, it does not stop an agent that has
  Bash. Writes to `.gitattributes`, `.git/info/attributes` and `.gitmodules` are not gated. The gate
  is not yet described in the product docs.
- **The gated merge commit is unsigned** (`mokata worktree merge` runs no signing program).
- **Language server:** pnpm and yarn global installs on Windows are unverified on a real install;
  trust is not bound to the server's command line, and the trust status says so.
- **CSV:** a single record over 64 MiB is refused; a keyed comparison of 1,000,000 rows in reverse
  order takes about 71 seconds (measured for 0.0.27); a keyed comparison matches keys exactly, so
  case matters, and there is no regex filter.
- **A path-swap race can still serve a swapped file** (2 in 1.2 million attempts in a test); Windows
  8.3 short names and alternate streams are unverified for the IDE's file reads on a real Windows
  machine. On a case-sensitive disk a directory named `.Git` is refused.
- **Not in this release, and not scheduled:** hunk-level stage and discard, PR review submit and
  other git hosts.
- **Carried over from earlier releases, not re-verified for this release:** the Windows IDE terminal
  and the `.cmd` hook launcher are not verified on a real Windows desktop; on Windows a spec proposal
  can wait ~20 s while another mokata process writes the same run's state; follow mode is unproven
  against a real `claude` session; runs created before 0.0.26 keep the previous re-entry behaviour
  until a new run is registered; a restarted MCP server is recognised only within two launcher
  processes of Claude's hooks; the clean-machine install workflow has not run on a release runner.

## [0.0.27] — 2026-11-04

**Read a change your way, check that it is proven, merge with evidence — in an IDE with three
tabs.** The review window gains split and unified diffs, image, CSV and theme support, Copy with
Context, a proof screen and a read-only language server; the PR check carries evidence; and a
visible write to `.git/hooks` or `.git/config` now asks for your approval.

### ⚠ Upgrade notes
- **Removed:** the HTML `mokata watch` dashboard (a manifest with `settings.ux.progress: dashboard`
  is refused with a message that names the fix), Vim navigation, the change treemap, the Replay
  scrubber, the rail and status footer, the extra palette openers, Close Others/Left/Right, and Copy
  Ref as a separate action (use Copy with Context).
- **Specs without a `tests[]` map must be re-emitted** to be graded by the PR check; there is no
  migration.
- **`mokata ci-check` now exits 2 when it cannot resolve the base to compare against** (for example
  a shallow checkout with `fetch-depth: 1`), and `--no-fail` does not soften it. The GitHub Action
  has a new `refused` output. A report-only job on a shallow checkout will now fail until it fetches
  the base.
- The default worktree policy (`always`) is now documented in the CLI reference.

### Added / Changed — reading a change (`mokata ide`)
- **Split or unified diff**, with the changed words inside a line marked, an ignore-whitespace
  switch that says how many lines it hid, and expandable context.
- **Image diff:** side by side, swipe, onion skin or pixel difference. An SVG is shown inert.
- **CSV and TSV as a table**, and a comparison of two versions by row position or by a key column. A
  file whose rows cannot be counted says why instead of "reload to count again"; a table no longer
  sticks on "loading..." after a sort or filter change.
- **Copy with Context** puts a symbol reference or a fenced excerpt on your clipboard, secret-scanned
  first. **Find Usages** lists where a symbol is used, from the code graph.
- **Themes:** dark, light, two high-contrast themes, or follow your OS. The find and palette boxes
  show a visible focus ring in every theme (they showed none in the high-contrast themes or in the
  palette); a test checks every focusable control in all four.
- **The explorer copes with very large repositories:** Expand all opens one visible level at a time,
  the tree paints only what is on screen, and Cancel stays in reach.
- **Read-only code intelligence from a language server** (go-to-definition, references, hover and
  document symbols), only after you trust the workspace (`mokata ide --trust`); the trust status says
  what will run. This is part of what the 0.0.26 notes promised for this release
  (`ID-LSP-READONLY-EARLIER`); call hierarchy is re-scheduled — see Re-scheduled.
- **A change explainer:** `mokata explain live` prints the Claude Code command; Claude writes the
  explanation on your own login and mokata keeps only the claims that cite a fact or a line range.
  mokata calls no model itself.
- **Three tabs: Review · Sessions · Code.** One "waiting on you" bar and an end-of-review state;
  Health holds the first-run help. Proof is a full-width view under Review; impact is in the
  inspector with an **Expand graph** view. Keyboard and screen-reader fixes ship with it.
- **`mokata watch --open` opens the IDE on the Sessions screen** (one window, reused). The terminal
  lanes (`mokata progress --lanes`, plain `mokata watch`) stay.

### Added / Changed — proving and merging
- **Proof screen:** each acceptance criterion, the tests that prove it (a test counts only by its
  full id, `path::Class::name`, found in the file's own syntax tree) and the code they cover, with a
  risk overlay.
- **`mokata suggest` and the "next step" hints** name the recorded fact each suggestion came from;
  the command they offer asks for its own consent.
- **The PR check carries evidence.** `mokata ci-check` (and the GitHub Action) can show the run's
  gate evidence and the committed run record, with paths as links and content in collapsible blocks.
  Anything cut for size is said, never silently dropped. `mokata evidence commit` writes the record
  behind your approval.
- **The spec check says "not checked" when it cannot grade.** An ungraded leg is shown as absent,
  never as a pass, and the verdict names the legs it did not check. An absent leg still exits 0;
  only a block exits 1.
- **The PR check works on a fresh repository:** committed specs carry their own
  acceptance-criterion-to-test map.
- **`mokata worktree merge`** merges a session's worktree only with full-suite evidence at the head,
  your approval and a compare-and-set commit point. If interrupted, `--recover` restores a clean
  state. It needs git 2.40 or newer.
- **Honest index coverage:** `mokata index` and the `index_status` tool say which languages are
  indexed and how many files were skipped as unsupported. It indexes Python only; before this
  release it said nothing.
- Cmd-P finds `kubelet.go` when you type it on the Kubernetes tree, and `mokata graph build --full`
  rebuilds a copied or renamed checkout. `scripts/bench_corpus.py` measures kubernetes, TypeScript
  and cpython.

### Security
- **A visible write to `.git/hooks` or `.git/config` now asks for your approval.** It covers
  file-tool writes and Bash that mokata can read (including a literal `cd`, one level of `sh -c`,
  and a `git config` command). It is not a wall — see Known limitations.
- **Well-formed private keys are redacted whole** in the context the IDE sends to a session (0.0.26
  could leak a whole key body).
- **`.git/` and `.mokata/` are refused on every IDE read route in any spelling of the name**, hard
  links into them included.
- Every IDE response carries `nosniff`; a GIF whose frame exceeds its declared size is caught; a git
  read that stalls says "git did not answer" instead of hanging.
- `mokata ci-check --base` refuses a value that starts with `-` (exit 2, naming it); before this
  release `--base=--output=<file>` made git write that file.

### Fixed
- The approval card keeps its keyboard focus and its note after Cancel, after a failed ask, and after
  a code is voided or expires; a decision made in a terminal shows on the card without a reload. It
  has a Cancel when the code ask hangs.
- Opening Terminal and pressing Tab before any session existed raised a script error; it no longer
  does.
- `mokata spec emit` from a linked worktree commits the spec into that worktree, not the main
  checkout.
- `mokata explain`, the IDE's hand-off to the terminal and the home screen's next step name the
  command the way your install named it: `/explain` after `mokata init`, `/mokata:explain` in the
  plugin.

- **Split view: copying a drag on one side copies that side's code only** — no line numbers, no
  screen-reader text and nothing from the other side, across hunks, in current Chrome and Chrome 141.
  A cross-hunk copy names the lines it skips.
- When you leave an image diff, mokata stops reading it from git straight away.
- **Windows:** language servers and test re-runs are found as real programs (`.exe` through
  `PATHEXT`) and their whole process tree is ended through a Job Object; `npm`, `npx`, `pnpm` and
  `yarn` run through `node` and their own script, never a `.cmd`; `path:LINE` cites with a drive
  letter, `%3A` file URIs and any spelling of `.MOKATA` are read correctly; a malformed stream name
  is never an alias of the store.
- A test whose runner could not start shows as **not run** in the review panel and is never recorded
  as failed.
### Re-scheduled
- **Call hierarchy from a language server** — published in the 0.0.26 notes as part of the read-only
  language server due in 0.0.27, and not in this release.
  It is re-scheduled to **0.0.28** (tracked as `ID-LSP-CALL-HIERARCHY`). Until then callers come from
  the code graph, which covers Python only.

### Known limitations
- **Windows test runs.** A test command that resolves only to a batch file (`mvn.cmd`, `gradlew.bat`,
  an explicit `.cmd`/`.bat`) cannot be run by mokata: the IDE re-run is disabled and the gated merge is
  not possible for that project, because the merge needs mokata's own suite result and merge-override
  does not substitute for it. Set the test command to a real executable (for example
  `node <runner.js>`), or merge that project from macOS, Linux or WSL. `run.cmd.` (trailing dot) is
  run and recorded as failed. The gated merge's own suite run is not held in a Job Object: a process
  the suite leaves behind can keep the run going or outlive it. A run where some tests passed and the
  rest did not run is reported as failed.
- **On Windows, mokata's private files** (tokens, server records, spill files) **keep the folder's
  permissions**; they are not owner-only.
- **Split view copy:** a drag that starts in a gap row, or a selection extended with Shift+Arrow,
  copies both sides; a cite can include a row the selection only touched.
- **`mokata index` is Python only.** Impact and blast radius from it do not cover Go, TypeScript,
  Rust or Java; the command now says so. The skipped count covers only javascript, go, rust and
  java, and `.pyi` / `.PY` files are counted as skipped.
- **On a very large TypeScript repository the impact ripple for a widely called function takes about
  74 seconds** (measured on the TypeScript compiler's own source, 15M lines, a function with 391
  callers; it is a visible job with Cancel), and the first search hit takes about 2.2 seconds.
  Kubernetes and cpython ripples took 1.5 to 3.3 seconds.
- **The `.git/hooks` and `.git/config` gate has limits.** It does not see a computed `cd` (`cd "$D"`,
  `cd -`, `popd`), Bash mokata cannot parse (variables, `eval`, heredoc-fed interpreters,
  `find -exec`, `xargs`), or commands that change config as a side effect (`git remote add`,
  `git push -u`, `git branch -u`). On a filesystem without file ids (FAT, exFAT, some SMB) a hard
  link to `.git/config` is not seen. **An agent with a shell can approve its own proposal with
  `mokata approve <id> --yes`**; the gate makes the write visible, it does not stop an agent that has
  Bash. Writes to `.gitattributes`, `.git/info/attributes` and `.gitmodules` are not gated (they only
  select a driver; the driver's program is defined in config, which is gated). The gate is not yet
  described in the product docs.
- **The PR check's spec leg is not part of the merge gate.** `mokata worktree merge` does not run it.
  The merge commit is unsigned unless signing needs no repository-chosen code.
- **Some mangled private-key shapes are still not redacted** in session context: a key whose marker
  has no trailing dashes, one or two dashes, a cut BEGIN line, a Unicode dash, or is built by joining
  strings. A key split across lines with no marker is not caught by the line scanner.
- **Other mokata commands that mokata prints still use the plugin form `/mokata:<name>`**:
  `mokata suggest`, the IDE's empty Sessions screen, hints and skill text. After `mokata init` type
  `/<name>` instead (or `/mokata-<name>` for review, init, doctor, resume and bug). The explain
  hand-off and the home screen are already correct.
- **The image pixel difference is shown but feeds no gate.**
- **Language-server support:** pnpm and yarn global installs on Windows are unverified; trust is not
  bound to the server's command line, and the trust status says so.
- **CSV:** a single record over 64 MiB is refused; a keyed comparison of 1,000,000 rows in reverse
  order takes about 71 seconds; there is no case-insensitive ordering or regex filter.
- **A path-swap race can still serve a swapped file** (2 in 1.2 million attempts in a test, 1 of them
  on 0.0.26); Windows 8.3 short names and alternate streams are unverified on a real Windows machine.
  On a case-sensitive disk a directory named `.Git` is refused.
- **Not in this release, and not scheduled:** hunk-level stage and discard, PR review submit and
  other git hosts.
- **Carried over from 0.0.26, not re-verified for this release:** the Windows IDE terminal and the `.cmd` hook launcher are not verified on a
  real Windows desktop; hook timings
  are measured on Linux only; on Windows a spec proposal can wait ~20 s while another mokata process
  writes the same run's state; follow mode is unproven against a real `claude` session; runs created
  before 0.0.26 keep the previous re-entry behaviour for a resumed or idle window until a new run is
  registered; a restarted MCP server is recognised only when Claude sits within two launcher
  processes of its hooks; the clean-machine install workflow has not run on a release runner.

## [0.0.26] — 2026-10-27

**Stability: a stable MCP server, sessions that keep their run, every session in its own worktree,
and an IDE that works on multi-million-line repositories.** Python 3.12+ and Claude Code 2.1.198+
are now required.

### ⚠ Upgrade notes
- **Python 3.12 or newer is required** (`requires-python >=3.12`); pip refuses older interpreters.
- **Claude Code 2.1.198 or newer is required.** `mokata doctor` names any Claude Code surface your
  version lacks.
- **Specs approved by 0.0.25 must be re-approved with a task plan.** A spec now carries `tasks[]`;
  `mokata doctor` names each affected run and the command (`mokata spec migrate <run>`, or re-emit /
  amend the spec).
- **Run `mokata setup claude` once after upgrading** so the new hooks, session-worktree settings and
  `.worktreeinclude` are wired (shown before you confirm).

### Security
- **Slash commands no longer `eval` a command string.** User or repository text reached the engine
  through `eval` in 19 command templates, a shell-injection path through `$ARGUMENTS` and command
  slots. It now arrives as single-quoted arguments.
- Per-PR security lints in CI: unquoted shell arguments, prompt-injection markers and hidden
  characters, secrets in shipped files, agentskills.io conformance, the MCP server's exact-version
  pin and the version lockstep. An opt-in manual `mcp-scan` workflow.
- A published security posture (`docs/security.md`): what runs where, what is written, no network by
  default, no API key, TTY-gated approvals, threat model.
- `mokata doctor` warns when `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN` is set (Claude Code ranks
  either above your Claude login); it names the variable, never its value.

### Fixed — sessions, runs and the MCP server
- **The MCP server no longer freezes while one tool works.** Tool calls run off the event loop, so
  parallel calls, pings and cancellations are answered at once. A call still working at its budget
  answers `running`; calling again with the same arguments joins the same work.
- **Spec amend is stable.** A retried `spec_amend`/`spec_emit` after a lost reply is answered from the
  record (`already_applied`) instead of re-opening an amendment that had landed; approval reuses the
  blast-radius verdict from the proposal (django: redeem 9 s → 0.3 s); a busy state lock answers a
  retryable `state-busy` instead of waiting without bound; the JSON-RPC stream is isolated from stray
  output.
- **Registration and amend no longer land on another run after a resume, a long idle or a dropped
  connection.** An MCP server Claude Code restarts (dropped connection, `/mcp` reconnect), or that
  starts after the session-start hook, keeps the session it serves; a resumed, idle or parallel
  window keeps the run it registered; the MCP and hook sides always agree. It never takes another
  window's session, a closed session in the same terminal tab, or the parent of a nested
  print-mode Claude. Re-entering an existing spec from a fresh window still lands on that spec.
- **A resumed session keeps its run at any stage**, including under a new session id
  (`--fork-session`), and its develop changes show in the IDE.
- A Claude Code window that never started a pipeline is no longer blocked by a run another session
  owns; it is told once that the gates are off for it.

### Added — workflow
- **Session worktrees.** Every Claude Code session works in its own git worktree
  (`.claude/worktrees/`, branched from HEAD); main-checkout edits are refused until it enters one
  (`mokata config set settings.sessions.worktree off` to turn it off). Runs, approvals and the IDE
  share one `.mokata/` store; change attribution is exact (`git diff` from the worktree's base).
  `--resume` keeps the binding. Code answers (`query`, `decompose`, `ci_check`, spec impact) follow
  the worktree the session edits.
- **Sync before ship.** A worktree behind its base cannot be merged: the IDE offers an
  approve-gated **Sync** (rebase; a conflict aborts and leaves the branch unchanged). `/ship` always
  says: fetch, rebase, re-run the full suite, then merge or open the pull request.
- **Task plan + plan-hash attestation.** A spec carries `tasks[]`, each with its criteria and write
  scope; the plan is approved with the spec and sealed with a SHA-256 hash. A write outside the
  active task's scope is blocked; a changed plan blocks implementation, `progress mark` and ship until
  re-approved. `mokata spec task status|start|done`.
- **Capped clarify:** at most 5 recorded clarifying questions, each with its recommended answer;
  unanswered ones proceed on stated `assumptions[]`.
- **Stop evidence gate:** a session or subagent that ends its turn claiming done is sent back with
  the missing evidence named (a RED test, an AC with no passing test, a stale or failed last run, a
  review with no verdict). Fail-closed; released with an audit row after three blocks in a row.
- **3-fix breaker and review-loop cap:** the third failed fix at the same failure blocks
  implementation writes until a new approach is approved; after five failed review rounds the sixth
  is refused with an escalation.
- **Model tier per role:** every role mokata spawns names its Claude Code model tier (explorer haiku,
  implementer sonnet, debugger opus, reviewer/final-reviewer with floors); below-floor spawns are
  blocked; tiers and measured usage are recorded (`mokata progress models`).
- **Grounded memory writes:** a learning citing a path, line, commit, symbol or link that does not
  resolve is refused; `retire_when` expiry predicates with a human-gated refresh; near-duplicates
  update the existing entry; `<private>…</private>` text is never stored.
- **Opt-in committed specs** (`mokata config set settings.specs.commit true`): approved specs also
  land in tracked `.mokata/specs/<run>.json`; `mokata ci-check` and `mokata docsync` check them
  against the code (`spec-drift`).
- **Approve in the IDE, safely:** every proposed durable write is a card with the full write and its
  `mokata approve <id>` command; from `mokata ide --foreground` you approve in the window with a
  one-time code printed to your terminal. `mokata approve <id> --reject`.
- **`mokata update`** shows the plan and release notes and asks one `Update now? [Y/n]`.
- **Plugin route installs a complete mokata** (one pinned `mokata[full]` environment through uv);
  `/mokata:doctor` and `mokata doctor --plugin`.
- **A/B benchmark** (`python -m bench.ab`, replay mode in CI, live runs on your own login); product
  docs may make no performance claim a committed result does not back.
- CI gates skill triggers with near-miss eval corpora (no model, no API key).

### Added / Changed — the IDE
- **One navigation:** Sessions · Review · Code · Search · Impact · Plan · Worktrees; one **Viewing ▾**
  context (a session, uncommitted changes, a write, two branches or a PR) that Review, the Code
  gutter and Search follow; `?` lists every key.
- **Every session in one place:** the Sessions screen lists every Claude Code session that ran in the
  repo (including read-only, blocked and pre-upgrade ones), with its changed files and diffs.
- **Multi-million-line repositories:** heavy work runs as visible jobs with progress, Cancel and
  partial results (no 20 s deadline); outline, symbols and go-to-definition (F12) from the code graph
  in every language it indexes; search pages through every hit (no 2,000 cap), searches files over
  1 MB and runs meaning search in 0.1–0.4 s warm on kubernetes; graph views draw the first ring of
  "What breaks" in about 1 s on 7.3M lines and never draw more than 150 nodes.
- **Closing the IDE with work running asks first:** finish in the background, cancel safely, or wait.
- **Welcome / first run:** a repo nobody set up opens on Welcome — what works now, what doesn't and
  its fix; nothing is written for a folder you merely open until you confirm.
- Syntax highlighting (~600 languages) in files, diffs and spec code blocks; tabs with session
  restore; one ⌘P palette with prefixes and in-file find.
- The embedded terminal works on Windows (ConPTY via `pywinpty`, in `mokata[ide]`).

### Changed — setup, hooks, code graph
- **Full mode installs in one go:** `uv tool install "mokata[full]"` then `mokata setup claude --mode
  full`. Setup only detects and wires, and ends with code-review-graph's index, the meaning-search
  index and ripgrep word search built, each with progress and Ctrl+C to skip. `--with-deps` is
  removed.
- **The code graph builds itself:** the first structural query on an unbuilt index starts one
  background build; `mokata graph build [--full]`. code-review-graph is "active" only when its index
  is built. An index that ever completed is never discarded by a rebuild or an interrupted update.
- **Faster hooks:** the per-prompt context hook no longer takes 5–6 s with code-review-graph
  (~75 ms p95 on a quiet Linux box); SessionStart serves slow facts from a background cache
  (~90 ms); observe hooks run through a stdlib-only emitter.
- On Windows, `--ide-bridge` hooks no longer cost ~1 s each while the IDE is closed.

### Fixed — code graph
- **code-review-graph's blast radius is mapped correctly** (it was always empty and routed to the AST
  reader). A blast radius cut at 20,000 references or 2 s can now be calculated fully on request.
- With code-review-graph installed but unbuilt, every query answered "0 results, structural" and the
  graph-required gate passed; unbuilt is now its own state and the floor answers.
- `mokata ide` on a repo without `mokata init` answered 500 on health, graph, impact and query.

### Removed
- `--with-deps` on `mokata setup` / `mokata init` (setup no longer installs).
- The warn-only `about_code` memory check (replaced by write grounding).

### Known limitations
- **This release has not run on the macOS and Windows CI legs.** It was tested on Linux (CI-equivalent
  full suite) and on macOS by hand; Windows setup, the Windows IDE terminal and the `.cmd` hook
  launcher are not yet verified on a real Windows desktop.
- **Hook timings are measured on Linux only.**
- **On Windows, a spec proposal can wait ~20 s** while another mokata process writes the same run's
  state without pause (Windows' file lock is not fair); it then completes.
- **Follow mode is unproven against a real `claude` session** end to end.
- **Runs created before 0.0.26 keep the previous re-entry behaviour** for a resumed or idle window
  until a new run is registered (they carry no creation time).
- **A session's restarted MCP server is recognised only when Claude sits within two launcher
  processes of its hooks.** A deeper launcher chain (e.g. the Windows `py.exe` stub) behaves as
  0.0.25 did — it refuses as ambiguous and never picks another run.
- **The clean-machine install workflow has not run on a release runner yet.**

## [0.0.25] — 2026-10-20

**Install in one step, frontend/backend domain stacks, and the CLI↔IDE bridge.** `mokata setup claude
--mode full` now installs everything its mode needs with the installer you used, asks once, and says
exactly what is missing. The review window (`mokata ide`) follows a live session, shows a run's plan
and spec, explains its call graph, stays responsive on a million-line repository, and has a health
panel. React and NestJS work routes to its own skills and gates.

### Added
- **`mokata setup claude --mode seatbelt|memory|full`** — one instruction, one `[y/N]` for the
  mode's dependencies (`--with-deps` to install without asking; `--yes` alone installs nothing), an
  outcome table that names each failure and its fix, the semantic memory tier switched on, and the
  code graph made visible from a `uv tool` environment. The question states the code graph's
  first-index cost (minutes and up to ~1 GB on a ~1M-line repository).
- **Plugin route, first session:** the briefing names what the repo's mode is missing and the one
  command that completes it (nothing is installed by the hook).
- **Domain stacks:** the graph-derived domain classifier now routes develop and review;
  `frontend-react`, `backend-nestjs`, `frontend-perf`, `frontend-security` skills; `react-web` and
  `nestjs-api` stacks with toolchain detection; a UI acceptance-criterion form (`kind: "ui"` with
  the default/loading/empty/error/disabled state matrix, refused by the completeness gate without
  it); six backed domain gates (`mokata gate check <gate>`) and one advisory (`render-regression`).
- **CLI↔IDE bridge:** an event bus with SSE fan-out; `mokata setup claude --ide-bridge` wires
  observe-only `http` hooks; follow mode; session join; OSC-8 links from `mokata query` into the IDE;
  bounded IDE context in the next turn; `ide_status`, `ide_open`, `ide_sessions` MCP tools; session
  browser, switcher and a risk-sorted needs-you marker; session time-lapse and change treemap.
- **Embedded terminal** in the IDE: opt-in (`mokata ide --terminal`), only for a human at a terminal,
  refused inside a Claude Code session; not available on Windows yet (said as its own state).
- **Plan view:** a drafted spec awaiting `mokata approve` is shown with that command; saved plan
  files (`.mokata/temp_local/plans/`, the repo's `plans/`) are listed and readable.
- **Graph view explains itself:** a "How the graph works" guide, a hint per view, a start card that
  says what a symbol is and offers the functions you changed, and a type-ahead symbol picker.
- **Health panel** in the IDE: a top-bar count of what is missing, degraded or out of sync (no spawn,
  no network at load); the panel adds `mokata doctor`'s verdicts with their fixes; force a rebuild of
  the code graph's index, mokata's AST index or the search index; update mokata with your installer
  on a confirmed click (the update check is a button — the only time the IDE goes online).
- **Impact on request:** a file with more changed definitions than the automatic pass calculates
  shows "8 of N calculated" and calculates the rest when you click.
- **`mokata setup claude --http-gates`** (off by default): the gate hooks as one `http` hook with
  `onFailure: "block"` to the IDE server.

### Changed
- **`mokata upgrade` uses the installer that owns the install** (`uv tool upgrade`, `pipx upgrade`,
  `pip install --upgrade`, `uv pip`); a dev checkout gets "git pull"; Windows + uv is deferred
  (the running `mokata.exe` is locked).
- **Hooks start faster:** lazy package imports, no `jsonschema` on every manifest load, record-only
  hooks exit before importing the engine outside a mokata repo. Gate hooks p95 117–320 ms → 68–128 ms;
  observe hooks outside a repo 80–100 ms → 25–38 ms (Linux).
- **The IDE runs nothing it does not need:** one freshness check per page action (a ripple went from
  24 git processes to 2); each request once at page load; nothing while idle; heavy graph work on its
  own bounded lane with a 20 s deadline, answered as "timed out — what to do" instead of hanging.
- **The run chooser lists runs with a spec first, then runs with a plan**, and says how many it shows.

### Fixed
- **Windows: cmd windows flashing** while the IDE ran, and from pyenv-win `.bat` shims wired into the
  status line, hooks and MCP (re-run `mokata setup claude` to unwire them; `mokata doctor` names it).
- **The IDE on a large repository:** impact on a widely-called function froze the server (now 1–2 s,
  marked as cut); first ⌘P 18 s → 0.3 s; memory grew ~11 MB per graph query; every graph question
  scanned every edge.
- **code-review-graph 2.3.9 answered nothing** (the handshake lacked `clientInfo.version`) while the
  status bar named it; results cut at 100 were shown as complete. Both fixed; a degraded graph is
  named in the status bar.
- **The plan and spec of an older run were not shown** when newer runs without them existed.
- **The ripple view drew only the centre symbol** (callers and tests were invisible).
- **The test suite wrote a run into the checkout it ran from** on every run.
- **`uv tool` on Python 3.10 could not read its own receipt** (no `tomllib`), so every extra failed.

### Known limitations
- **On Windows, `--ide-bridge` costs ~1 s per hook while the IDE is closed.** Windows retries a
  refused localhost connection; the hook still fails open. The bridge is off by default.
- **CI runs Python 3.12 only.** The declared 3.10 floor has a weekly workflow (`python-floor.yml`)
  that has not yet run on a release runner.
- **code-review-graph's blast radius is answered by mokata's AST reader.** CRG's traversal returned
  every blast radius empty; until a correct mapping exists, impact under CRG is Python-only.
- **A blast radius is cut at 20,000 references or 2 s.** On a function called from tens of thousands
  of places the IDE says "not determined — cut at …" rather than calculating it fully.
- **Observe hooks inside a mokata repo take 54–125 ms (p95, Linux) against a 50 ms budget.** Gate
  hooks and observe hooks outside a repo meet theirs. macOS and Windows timings are not measured.
- **Follow mode is unproven against a real `claude` session.** The bus, hooks and page are tested;
  "edits appear within 1 s" has not been measured end to end.
- **The embedded terminal is POSIX-only.** On Windows the IDE says it is not available.
- **The clean-machine install workflow and the Windows no-console-window test have not run on a
  release runner yet.**

## [0.0.24] — 2026-10-17

**A patch for two Windows reports against 0.0.22 (OSS #82, #83) and a lighter CI gate.** Long test
suites can now be baselined over MCP, an agent's `gate override` stops wasting a call, an approved
spec commits from its `proposal_id` alone, and a degraded `session_save` says what failed.

**0.0.23 was tagged but never published to PyPI**: its release workflow's test legs were cancelled
at their 22-minute ceiling (no test failed), so `build` and `pypi` never ran. 0.0.24 carries every
0.0.23 change and is the first published release since 0.0.22.

### Fixed
- **`baseline` over MCP can wait for a slow suite (#82).** The 120 s MCP budget is now a repo
  setting: `mokata config set settings.mcp.test_timeout_seconds 300` (clamped to the 600 s terminal
  bound; a bad value falls back to the default). The timeout message names the setting.
  `spec_check`'s 60 s timeouts in the report came from 0.0.22's per-symbol corpus walk, fixed in
  0.0.23.
- **`mokata gate override` inside an agent's shell refuses up front (#82).** Claude Code marks its
  shells with `CLAUDECODE=1`; there, without `--yes`, the command prints the plan and names `--yes`
  instead of asking a question nobody can answer (on Windows those shells claim to be a terminal).
- **`spec_emit` with only `proposal_id` commits the approved spec (#82).** The proposal saves the
  exact payload it hashed; the redeeming call reloads it, and the content hash still refuses any
  change. Re-sending the full payload keeps working.
- **A degraded `session_save` names its cause in the MCP result (#82, #83).** The result carries
  the error type and errno (never the message text). The Windows `PermissionError` behind both
  reports was another mokata process holding the state file — retried since 0.0.23.

### Changed
- **The release workflow's test ceiling is 32 minutes (was 22).** The 0.0.23 suite outgrew the old
  ceiling — re-derived from the slowest completed leg (1240.6 s) x 1.5.
- **CI runs Python 3.12 only.** The three Python 3.10 legs are gone from the PR gate and the tag-time
  matrix is 3.12 only (it was 3.10–3.13).

### Known limitations
- **The declared `requires-python = ">=3.10"` is untested.** No workflow runs Python 3.10 or 3.11
  any more — a bug that exists only below 3.12 (like 0.0.15's ISO-date split) would reach users
  first. `tests/test_ci_matrix_floor.py` pins this so it is never mistaken for coverage.
- **Recording RED still runs the whole suite.** A suite slower than the 600 s cap cannot be
  baselined over MCP even with the setting; run `mokata baseline` from a terminal.

## [0.0.23] — 2026-10-16

**The release where a stranger can install mokata, a Python repository is read as the user's own
code, and the review window becomes a place to navigate.** 0.0.23 makes the plugin stand alone — its
MCP server starts through `uvx` with no pip step, each hook fires once when the plugin and
`mokata init` are both wired, and no project command is shadowed by a Claude Code built-in. It stops
reading virtualenvs as source and runs a project's tests in the project's own Python. `mokata ide`
gains navigation, search, call-graph visuals and a plan/spec viewer. It builds the machinery the
"Proof" programme needs — a gate enforcement ladder, spec anchors, a spec-quality battery, typed
gate evidence and an eval harness kept outside the product — and **none of the proof measurements
has been run**: the harness exists, its numbers do not. **Several exit criteria are not met, or not
yet demonstrated live**, and *Known limitations* names each one rather than rounding it up.

⚠ **Five project-scope commands are renamed.** `mokata setup claude` / `mokata init` now write
`/mokata-review`, `/mokata-init`, `/mokata-bug`, `/mokata-resume` and `/mokata-upgrade`, because
Claude Code's own `/review`, `/init`, `/bug`, `/resume` and `/upgrade` shadowed them. Re-running
`mokata setup claude` (which `mokata upgrade` runs) removes mokata's old files. The plugin's `/mokata:review` etc. are unchanged. See *Fixed*.

⚠ **The plugin's MCP server now needs `uv` on your PATH.** It is launched as
`uvx --from mokata==0.0.23 mokata-mcp`; without `uv` it does not start, and `mokata doctor` says so
(`plugin-mcp-unresolvable`). See *Changed*.

⚠ **A new refusal and new advisory findings.** `spec_emit` and `mokata spec emit` now run a
spec-quality battery and refuse a spec it finds structurally broken or with an untestable
criterion. Its approach-coherence findings (a spec at odds with the approved approach or its
deferred decisions) are **advisory** in this release. `mokata doctor` gains warnings for an
in-project or shadowed mokata install and for stale worktrees; none changes its exit code. See
*Added*.

### Added

- **The plugin stands alone.** `/plugin marketplace add JasGujral/mokata-oss` and
  `/plugin install mokata@mostack` give you the MCP server and the hooks with no prior pip step:
  the server starts as `uvx --from mokata==<plugin version> mokata-mcp`. The pin is a guarded
  version field (`plugin.json:mcp-pin`), so `release-check` refuses a plugin that would start a
  different mokata than its own version.
- **Tests run in the project's Python, activated or not.** The baseline and TDD gates used to inherit
  mokata's own process environment — from the MCP server, a hook or the IDE that is whatever Claude
  Code was launched with — so `pytest` was missing or ran without the project's dependencies, and
  the baseline read a false RED. The environment is now resolved in order: `settings.python`, then
  `$VIRTUAL_ENV` / `$CONDA_PREFIX`, then an environment inside the repository found by its marker
  (`.venv` preferred), then `poetry` / `pipenv`, then the system Python — **and the one used is
  named** in the baseline report and in a `mokata doctor` info line (`project-python`).
- **`mokata ide` is a place to navigate, not only to review.** (`pip install "mokata[ide]"`.)
  - **Navigate:** a changed-files navigator (`]`/`[` next/previous file, `j`/`k` next/previous hunk,
    unseen-since-last-look marks), ⌘P over changed files, files and symbols, an outline, and
    defs / callers / callees / refs / implementers / blast radius / history for any symbol, each
    with a `basis` badge. **Every answer is the graph's own:** the IDE returns the same bytes as
    `mokata query … --json`, a new flag. ⌘P ranks with `rapidfuzz` when it is installed and
    otherwise with a pure-Python floor; the page names which.
  - **Search:** word and regex search (`rg` when present, otherwise a labelled pure-Python floor),
    and **Meaning** — semantic code search on mokata's own local embedding path
    (`pip install 'mokata[embeddings]'`), with no code-review-graph and no API key. Without the
    extra it says "unavailable" and shows no results. The model is never downloaded on its own:
    one **Fetch** button is the one user-initiated network call.
  - **Graph:** a blast-radius ripple, a symbol focus view, a call-path tracer and an untested-path
    finder, on Cytoscape.js (MIT), **vendored** with its licences and a pinned sha256 per file — no
    CDN, it renders offline. Every edge shows its `basis`; a lexical edge is drawn dashed and never
    claims coverage. Sub-graphs are capped at **2,000** nodes, past which the answer says
    `truncated`.
  - **Plan:** the approved approach and the spec for a run, every archived spec version, the
    open-amendment state, and a lifecycle strip (brainstorm → ship, with gate blocks and amendments
    on their stage). In team mode it reads the team store; an unreachable team store says so and
    never shows local data in its place.
  - Every chooser is a searchable, keyboard-driven combobox; each column scrolls on its own; the
    mode, panel, open file and line are restored per repository.
- **A gate enforcement ladder.** A gate now declares `enforcement`: `advisory`, `soft` or `hard`.
  An advisory gate never blocks and ledgers what it would have blocked (`gate_advisory`); soft
  blocks with an override that is ledgered; hard refuses. **Every one of the 9 backed gates is
  hard**, and an omitted level defaults to hard, so a missing field can never be how a gate stops
  blocking. Promotion is proposal-only and goes through the human gate: an advisory gate with a
  clean streak (default **5** evaluations that would not have blocked) is proposed, never promoted
  on its own; an approved promotion lands on **soft** (it blocks, and a human override gets through
  and is ledgered), never straight to hard. The four Karpathy gates, which never blocked, are
  labelled `advisory`.
- **A spec-quality battery before consent.** `spec_emit` and `mokata spec emit` judge the spec
  last, after every earlier refusal: structure, untestable criteria, consistency with the approved
  approach and its deferred decisions, overlap with saved specs and decisions, unresolved code
  anchors and failure-mode coverage. Revise is counted per run; after **3** cycles it escalates,
  and — when coherence enforcement is switched on — a finding rooted in the approach regresses the
  run to brainstorm, ledgered as `spec_regress`. Approach coherence, overlap, unresolved anchors
  and failure-mode coverage are **advisory** in this release, so nothing is refused or rolled back
  on them (see *Known limitations*).
- **Acceptance criteria carry code anchors.** At emit each criterion gets up to **5** anchors —
  from the approach's decisions, its impact lens and the spec scope — and an anchor that does not
  resolve is a warning, never a block. A spec without anchors serialises byte-identically.
  `mokata spec show` / MCP `spec_show` list them.
- **Spec history is readable.** `mokata spec show --versions` and `--version N`, and MCP
  `spec_show(version=, list_versions=)`. Every answer now says which version it is and whether it
  is superseded. The spec skill now asks one question — refine first, or standalone? — before
  drafting a spec with no approved direction on record.
- **Develop turns carry live evidence.** In the develop stage of a bound run, the per-turn context
  re-checks the approved approach's consumer list against a live blast radius (MISSING / STALE),
  names decisions recorded on the files touched, and lists guard clauses in touched Python files —
  inside the 300-token turn budget, ahead of recalled memory, and never as a second channel.
- **A blast radius from the grep floor says it is degraded.** `mokata query` prints a `⚠` line with
  the reason and the remedy; MCP `query` adds `impact_degraded`. A structural answer is
  byte-identical to before.
- **Typed evidence per gate outcome.** A gate decision carries `artifacts[]` and `tested[]`; the
  completeness gate records one check per acceptance criterion, appended to
  `.mokata/temp_local/evidence/<run>/evidence.jsonl`. It is reported beside the verdict and never
  changes it.
- **Intentions: memory that comes due.** `kind=intention` records a commitment with a due date, a
  keyword or a path. It is checked at SessionStart and in the healing sweep — no daemon — and the
  briefing says how many are due. Approving a due intention archives it; deferring leaves it to
  resurface. Create one through MCP `remember` (`due_at`, `when_keyword`, `when_path`), behind the
  same human gate; the due condition is part of the approval's hash. No schema change.
- **`mokata suggest "<intent>"`** recommends pipeline skills from free text ("flaky test" → debug)
  with a fixed, whole-word table, combined with the existing flags. An unmatched intent returns
  nothing rather than a guess. MCP `suggest(intent=…)`; without an intent the answer is unchanged.
- **Worktree housekeeping.** `mokata worktree clean [--yes]` previews, then removes worktrees that
  are merged, clean and have no live session, and prunes ones whose directory is gone.
  `mokata worktree remove <path|label|branch> [--force]` refuses the main checkout, a live session
  (not overridable) and a locked worktree, and refuses dirty or unmerged work without `--force`.
  Branches are never deleted. MCP `worktree_clean` / `worktree_remove` are propose-only behind a
  human-minted approval. The briefing names worktrees new since the last session, once, and
  `mokata doctor` raises `worktree-prunable`, `worktree-merged`, `worktree-registry` and an info
  `worktree-idle`.
- **`mokata` on its own prints a home screen** — version, mode, profile, the active run and stage,
  approvals waiting on you, whether the gate hook resolves, and what to run next — and exits 0.
  An uninitialised directory is pointed at `mokata init` and `mokata tour`.
- **A cache-prefix notice.** mokata fingerprints the stable briefing prefix per session; when it
  changes mid-session, one line says the next briefing will miss the prompt cache once, and names
  the segment. It is written only on a first sighting or a change, and is said once.
- **MCP failures name their remedy as a field.** Every non-success MCP result whose message names a
  `mokata …` or `/mokata:…` command now carries it as `remedyCommand`. List reads (`recall`,
  `skills`, `suggest`, `rules`) carry a `count`, and an empty list says why it is empty.
- **Every curated skill has an *If this appears stuck* section** with a runnable `mokata` command,
  enforced by a lint.
- **Install warnings.** `mokata doctor` and `mokata setup claude` warn when mokata is installed
  inside the project's own virtualenv (`install-in-project-env`) or when another `mokata` on PATH
  is a different version (`install-shadowed`), and name `pipx`, `uv tool` and `brew`. A source
  checkout of mokata itself does not warn.
- **A harness-certification rig for `mokata-mcp`.** Six criteria (C1 config written by setup · C2
  starts over stdio · C3 the tool list equals this mokata's registry · C4 `status` answers with this
  version · C5 `remember` refuses without a human mint · C6 a memory round-trip), a stdio contract
  suite, an owner checklist and a matrix in `docs/reference/harness-cert-matrix.json`. **It
  certifies nothing yet** — see *Known limitations*.

### Changed

- **Install docs lead with one instruction that both sets mokata up and updates it** —
  `uv tool install --upgrade mokata` (or `pipx install --force mokata`), then `mokata setup claude`
  (it runs `mokata init` on a new repo and only refreshes the wiring on an existing one) — then the
  plugin as the alternative, and plain `pip` last, with the reason: inside a project's virtualenv it mixes mokata's dependencies into
  yours. The README's install block is on its first screen. The listing notice now points at the
  community plugin marketplace, where mokata is pending submission, rather than a directory that
  was the wrong channel.
- **Python environments are pruned by what they are, not what they are called.** The walker, the
  index, the IDE tree, search and `mokata query` skip any directory carrying `pyvenv.cfg` or
  `conda-meta/`, plus `__pypackages__` and `site-packages`. A real package named `env/` with no
  marker is still read.
- **`gate_block` and `subagent_finished` events carry the run's real stage.** They used to say
  `develop` whatever the stage; a run with no stage recorded keeps that label.
- **Errors for an unknown subcommand and an unloadable surface print to stdout**, with the remedy;
  stderr is left for diagnostics.

### Fixed

- **A blast radius on a Python repository timed out, and with it `spec amend`.** The grep floor
  re-read the whole tree for every symbol at every hop, and on a repository whose virtualenv was
  walked as source that was tens of thousands of files read dozens of times; the amend impact lens
  refused every widening as `blast-radius-timeout`. The corpus is now read **once per query**, with
  an identical answer, and a whitespace target (an acceptance criterion handed to the lens) costs
  no walk. **Measured:** a repository of 300 source files with a 15,000-file un-dotted virtualenv —
  0.0.22 did not answer in 300 s; 0.0.23 answers in 0.1 s.
- **Virtualenvs were read as the user's code.** Only `node_modules` was pruned, so `venv/`, `env/`,
  any-named venvs and in-repo conda environments filled the graph, the index, the IDE tree and
  search with third-party code, and `defs` / `callers` named it. The IDE's live diff no longer
  lists an un-ignored venv either.
- **Each hook fired twice with the plugin and `mokata init` both wired.** Every plugin hook now
  carries `--via-plugin` and stands down only when `settings.json` wires the same hook on the same
  event, with a tool matcher that covers at least the plugin's, *and that hook resolves*. A dead or
  older, narrower settings hook (a 0.0.21 gate-guard without `Skill|Agent|Task`) never silences
  the plugin's.
- **On Windows, the session registry's liveness probe could end the process it asked about**
  (`os.kill(pid, 0)` is TerminateProcess there). It now looks with `OpenProcess` +
  `GetExitCodeProcess` and never calls `os.kill` on Windows.
- **A venv that is not gitignored no longer slows every graph query.** Git's untracked-file list
  is filtered by the same environment markers as the walker, so the freshness check no longer sees
  tens of thousands of "changed" files.
- **Project commands shadowed by Claude Code built-ins** — `/review`, `/init`, `/bug`, `/resume`,
  `/upgrade` — are written as `mokata-<name>.md` (`/mokata-review` …). Re-running
  `mokata setup claude` removes mokata's own renamed or retired command files — those marked
  `description: mokata ·` — and never a file of yours.
- **`spec_amend` in a resumed session picked the wrong run.** With two or more pipelines in one
  repository, the MCP server could not tell which Claude session it served, fell back to its own id,
  and refused with `spec-persisted` — the live symptom after `/resume`. The hooks now record each
  session against the Claude process, and the MCP server walks its own process ancestry to find
  the session it serves, refusing a recycled pid, a shared ancestor (tmux, an IDE host) or a stale
  writer. `spec_amend`, `spec_emit`, `decompose`, `spec_show`, `progress_mark` and the review verdict
  resolve through it.
- **`mokata ide`'s 0.0.22 bounds:** the launch takes a per-repository lock on Windows as well as
  Linux and macOS, so two launches start one server; stopping a server no longer probes it with
  `os.kill(pid, 0)`; the first-write snapshot index is locked; and pruning keeps every BEFORE a
  surviving session diff still needs.

### Removed

- The `Gate` "advisory/no-gate" wording in the pipeline renderer: an ungated phase is now
  `(ungated)`, because `advisory` means an enforcement level.

### For contributors

None of this changes the published package.

- **The release waits are three-state.** `release.sh` reads a CI run's conclusion when the watch
  drops, so a network reset is UNREADABLE (exit 4, retried with backoff) and never a red; a release
  held at the `pypi` environment approval is PENDING (exit 3, with the approve URL) and re-running
  the same command finishes the tail; a release run that failed refuses at once.
- **precut runs the whole integration suite**, exactly as `release.sh` does, not only the touched
  modules.
- **New tests meet Windows first:** a lint over `tests/` refuses `os.kill(x, 0)`, an unguarded
  `mkfifo`, and `HOME` set without `USERPROFILE`; five existing sites were fixed.
- **CONTRIBUTING explains the plugin cache:** Claude Code keeps one copy per plugin `version`, so
  try a change with `claude --plugin-dir <checkout>` and the installed copy disabled.
- **`NO-API-KEY-GUARD` has a test.** A sweep over `src/mokata/` refuses LLM SDK imports, API-key
  environment names, credential-store reads, `claude -p` spawns, provider API hosts and any import
  of the eval harness. Its allow-list is empty and pinned empty; the baseline is 0 findings.
- **The G2 eval harness lives in `bench/`, outside the wheel** (`python -m bench.g2`): conditions
  checked for contamination from the stream's own `init` event, starter tasks on fresh clones, the
  agent on the operator's login with every API key scrubbed from its environment, a separate judge,
  interleaved repeats, a run archive, and `STUDY.md` generated from the archive alone. It builds
  the public proof page (`page`), context continuity (`continuity`), the lean-MCP comparison
  (`lean`) and PIPE-TOKEN-AUDIT (`audit`). `bench/locomo` is the LOCOMO benchmark harness with its
  eight pins. The only key it reads is `MOKATA_G2_JUDGE_API_KEY`, for an opt-in API judge.
- **`scripts/bench_ide_fuzzy.py`** measures the explorer walk and ⌘P over a generated 100,000-file
  tree; **`scripts/vendor_ide_graph_libs.py`** re-fetches the vendored graph libraries against
  their registry integrity and `--check` verifies them offline; **`scripts/harness_cert.py`** runs
  the certification contract and records the matrix.

### Re-scheduled

No published commitment named **0.0.23**, so nothing slipped from this release. One item from an
earlier release's notes is still open, and is restated so it is not lost:

- **The CI ceiling re-derived from the public mirror.** The v0.0.21 notes said it was, with the
  internal-tooling suite's recorded local gate, re-scheduled to **0.0.22** (tracked as `INTERNAL-ONLY-TESTS-RUN-ON-NO-RUNNER`).
  The gate shipped at 0.0.22; no stage of 0.0.22 or 0.0.23 built the ceiling half. **These notes
  name no new release for it.** Contributor-facing.

### Not in this release

Planned work that did not ship. None was promised in published notes. **These notes name no release
for any of them**: each is tracked, and none has work booked against a release yet.

- **Any real run of the proof engine** — no G2 run, no proof page, no audit report, no LOCOMO
  number. Each needs paid runs on the owner's account.
- **A lean MCP surface.** `settings.surface.lean` exists only as an unadopted stub in `bench/`;
  nothing in the product reads it, and adopting it needs a measured win and the owner's go.
- **`mokata setup` writing MCP config for Codex CLI and Copilot CLI.**
- **A `mokata search` CLI**, retired by ruling; the IDE's search is not exposed as a command.
- **The rest of the IDE's px0 parity rows:** a file-system watcher, explorer/`.gitignore` parity
  with `git check-ignore`, and a crash-safe restart beyond the existing stale-record handling.
- **The editing half of `mokata ide`** and **a cross-turn read cache** (`ReadCache`), as at 0.0.22.
- **The community-marketplace and awesome-claude-code submissions**, which need the owner's
  credentials.
- **Two Windows-only test skips** that need a Windows host to grade. Contributor-facing.

### Known limitations

- **The proof machinery is built and has not been run, so there are no proof numbers.** The G2 eval
  harness, the public proof page, context continuity (CTX-CONT), the lean-MCP comparison (AXI-LEAN)
  and PIPE-TOKEN-AUDIT exist and are tested against fixtures; **no real G2 run has been made, and
  every counter is unmeasured.** The proof page refuses to render without a complete real run;
  the audit renders only a template marked "FIXTURE RUN — NOT THE AUDIT"; continuity will report
  *UNTESTED* until a seeded task long enough to compact exists; lean adopts nothing even on a win.
  The `claude` CLI flags and stream-json shapes the harness relies on were written from the
  documented interface and not exercised against a live binary; headless runs leave mokata's
  human-gated writes unanswered, so G2 measures mokata with its gates waiting; and the four tasks
  are starter tasks the owner has not ratified.
- **`mokata-mcp` is certified on no client.** The rig passes all six criteria locally for Cursor and
  Gemini and C2–C6 for Codex and Copilot, which proves the server half only; no real client was
  run and every cell of the matrix is `untested`. C1 cannot pass for Codex CLI or Copilot CLI,
  because `mokata setup` writes no MCP config for them — the checklist gives the snippets to verify
  by hand. The server's `initialize` reports the MCP SDK's version (1.30.0) rather than mokata's,
  and `mokata setup` writes a bare `mokata-mcp` that depends on PATH.
- **The LOCOMO benchmark cannot publish.** Its stop condition refuses publication while a ranker it
  measures is disclosed as regressed — arm D's MRR divergence (**−2.75pp** at 100,000 items) is
  open, and the vector tier's **−0.81pp** was retired unfixed — and the field figure it would be
  compared against is recorded as unverified. No run has been made.
- **Spec-quality failure-mode coverage and approach coherence are advisory in this release, by
  decision.** Enforcing failure-mode coverage refused
  about 60 existing emit paths across 7 suites, so it ships computed, returned and ledgered on every
  verdict, behind `ENFORCE_FAILURE_MODES` = off. The "rules" member is overlap with saved specs and
  decisions only, and the battery does not run on `run_pipeline`'s emit.
- **An earned gate promotion lands on `soft`, not `hard`.** A promoted gate can still be overridden
  by a human, ledgered; hard remains a declared level only. No gate
  ships `advisory` except the Karpathy four, so nothing has been promoted. `advisory_gate_report` is
  not yet wired into `mokata govern`. The gate hook's gates (approach approval, spec persisted, TDD,
  scope) are not routed through the ladder and are pinned hard by a test; MCP `spec_emit` and spec
  amend reach the completeness gate without a ledger, so they leave no `rule_block` entry and
  persist no evidence. In 26 shipped SKILL.md files `(advisory)` still means *prose-only*, not the
  enforcement level.
- **Binding a resumed session to its run** needs the resumed session to keep its session id: if
  Claude Code gives it a new one, nothing is bound and resolution falls back exactly as before. It
  has **not been run on real Windows**; the first turn after the MCP server starts or restarts falls
  back until the next prompt refreshes the record; on macOS each resolution costs one `ps` call,
  roughly 20–50 ms, uncached; and when a sibling Claude under the same tmux or IDE ancestor wrote
  and exited while yours has no mokata hooks, the shared ancestor can be accepted.
- **`mokata ide`'s new bounds.** **Meaning** search has not ranked with the real model here — the
  model host was unreachable from the build sandbox — only with a deterministic stand-in. The
  **team-mode** plan viewer was tested with a fake transport carrying a real bundle, never a live
  PostgreSQL, and a team bundle carries the current spec only. ⌘P over 100,000 files measured a
  median per-query p50 of **38.3 ms** with `rapidfuzz` and **41.5 ms** on the floor, against a
  target of under 30 ms; the walk took **555 ms**. Windows and macOS were not executed; parity is by
  construction and the mirror's legs. There is no file-system watcher — an edit outside a session
  shows on the next git or snapshot event, or a reload — the explorer does not read `.gitignore`,
  shell writes are not snapshotted, and the window has not been run on a real Mac.
- **A reported failure installing mokata into a project virtualenv is not closed.** It cannot be
  reproduced without the owner's command, error text and venv tool; `requires-python >= 3.10` is
  enforced, and the isolated-install docs and the self-contained plugin may already cover it.
- **Install routes.** `mokata upgrade` still proposes `pip install -U mokata` whatever the install
  route — after `pipx`, `uv tool` or `brew`, use that tool's upgrade. The shadowing check compares
  versions only, so a second install of the same version is silent. The Homebrew tap's currency
  was not checked.
- **The plugin's pinned `uvx` launch needs the version on PyPI.** Between the moment a release
  reaches the mirror's main branch and the moment PyPI publishes it (a human approval), a fresh
  `/plugin install` gets an MCP server that cannot start; it starts once PyPI has the version.
- **The review window serves any file inside the repository it is pointed at**, `.env` included, to
  the paired localhost page. The IDE's semantic search writes its index under `.mokata/` and can
  download a model when you click to do so.
- **The `review` and `bug` Agent Skills share a name with Claude Code built-ins**; only the slash
  command files were renamed.
- **The Proof plumbing has narrow edges.** Spec anchors are checked lexically — a name present in a
  file — and are not graph-queried at emit. Develop-turn guards cover Python files only, and the
  evidence is recomputed each develop turn (up to three blast-radius queries). Only the
  completeness gate produces typed evidence, and "proven" there means mapped to a test, not a test
  that passed. Intention keywords see the branch name and changed paths, not your prompt; there is
  no CLI verb to create an intention, and a sweep with keyword or path triggers adds a bounded
  `git` call. `mokata suggest` matches a hand-tuned table and does not parse negation. The
  cache-prefix notice fingerprints mokata's briefing prefix only, not MCP tool definitions.
  `remedyCommand` is MCP-only, `consolidate_proposals` still fails the empty-state lint, and other
  subcommands still print some errors to stderr.
- **This release's exit criteria are not all met, and the ones that are not are listed here rather
  than rounded up.**
  1. **A release converging through the `pypi` approval is not yet demonstrated live.** The PENDING
     and UNREADABLE states are graded against fakes; that GitHub reports an approval hold as
     `status: waiting` is owed to the first cut that runs this code.
  2. **A stranger's install is not demonstrated on a clean machine.** The plugin's `uvx` launch and
     each-hook-once are tested through the real entry points, not in a live Claude Code session.
  3. **Python repositories: met by the tests** — the walker the index and the IDE tree share, and
     `defs`, return project files only; the baseline runs the repository's environment from an
     un-activated parent and names it.
  4. **The IDE criterion is not met as written.** ⌘P's p50 is above 30 ms (above); IDE answers equal
     `mokata query`'s byte for byte; Meaning answers without code-review-graph and says
     "unavailable" without the extra; the four visuals render offline; the Windows and macOS legs
     were not seen.
  5. **Proof: not met.** No real run, so no counters, no reproduced study, no compliance table, no
     per-turn context reading and no certified harness. `NO-API-KEY-GUARD` is green over
     `src/mokata/` with the harness present.
  6. **The gate ladder is built:** a gate can ship advisory and ledger what it would have blocked,
     and is promoted only through a human-gated proposal — landing on soft.
  7. **Order-independence still stands at nine seeds of ten.** No stage of this release recorded the
     tenth.
- **Carried from 0.0.22, unchanged.** After a run ships its spec scope keeps applying — start a new
  `/mokata:brainstorm` for further work. Read-only subagents are not judged on MCP tool calls. The
  shell lane reads commands and does not run them; the parser remains a heuristic. An agent id
  outside `^[A-Za-z0-9_-]{1,80}$` gets no subagent contract. A conversational run is bound only when
  a pipeline was asked for by name. `ReadCache` is blocked by the harness. Graph freshness still
  misses a source file in no baseline that git will not name, and on Windows a same-size write that
  restores the mtime — rebuild the code graph yourself after a restore or a vendor drop; at most
  **500** drifted paths are hashed per query and **5000** deletion records kept. The token estimate
  has been measured once: real output tokens at **1.552×** the `chars/4` estimate over **5**
  calibratable responses. **TypeScript is an optional extra** and **plain JavaScript is not covered
  at all**. **The PostgreSQL floor is enforced and one dimension of its evidence is manual**
  (**PostgreSQL 16.13** is not a PostgreSQL 14). The Windows notification sound is called, not
  verified; on Linux an MCP gated write with no audio player makes no sound; `LISTEN`/`NOTIFY` does
  not survive a transaction-mode pooler. The branch-protection degraded pass is bounded, not closed
  (maintainer-facing). The PR gate still takes 26–31 minutes against a target of under 10, last
  measured at the **0.0.18** cut (contributor-facing).

## [0.0.22] — 2026-10-11

**The release where a run keeps one identity and its gates hold wherever the agent writes.** 0.0.22
ships the half of the events programme that 0.0.21 named as missing — one run from registration to
ship, a conversational run the phase gate binds, and review with a measured caught-at-review rate —
and then closes the ways around the gates that this work exposed: a shell write now meets the same
run-state gates as a `Write`, a gate's position is re-stated after compaction, a subagent works
under a contract, and an agent can no longer delete or forge mokata's own run record. It adds
`mokata ide`, a read-only review window. An independent verification pass ran against the built
release and its findings are fixed under *Fixed*. **Several exit criteria are not met, or not yet
demonstrated live**, and *Known limitations* names each one rather than rounding it up.

⚠ **Claude Code 2.1.0 or newer is now the minimum.** Below it nothing fails loudly — the hook that
would have fired simply does not — so `mokata doctor` names each feature that is off. See *Added*.

⚠ **Two refusals are new and you may meet them.** A review recorded as passed while it raised a
Blocking finding is refused, and in a session running a pipeline a shell command mokata cannot read
is refused. See *Changed*.

### Added

- **One run identity from registration through ship.** `run_finished` is the ship-completion
  event: `mokata progress finish --landing merged|pr|kept|discarded`, or the `run_finish` MCP tool.
  It stamps `completed_at` and retires the run exactly as entering the ship stage does, and it
  projects into the typed stream as `PhaseTransition(ship, finish)`. **It is never recorded
  run-less:** with no run, or with several and none identifiably the caller's, it is refused
  (`FinishRefused`, CLI exit 1) and nothing is written. The ship skill records the finish. The new
  `progress_mark` MCP tool is the twin of `mokata progress mark`, with the same ambiguity refusal.
- **A conversational run registers, and the gate waits for it — one claim per session, so parallel
  runs each get their own gate.** When a session asks for `/mokata:brainstorm` — typed, or through
  the model's own `Skill` call — mokata records a claim for that Claude Code session. Until the run
  registers, an implementation write in that session is blocked as `run-registration`, with the way
  out named. A new PostToolUse hook, `run-bind`, binds the session to the run id the MCP server
  itself returned, so there is one identity, not two. A bound session is policed by exactly its own
  run whatever else the repository holds. **Measured, parallel:** two sessions bound to two runs in
  one repository got two different verdicts (`spec-persisted` and `no-code-without-failing-test`);
  before this release the gate failed open for both. A session that never asked for a pipeline has
  no claim and is not policed, as before. `run-registration` is not overridable.
- **Review has a measured caught-at-review rate.** Every run-state gate block is now recorded as a
  `gate_block` progress event keyed to the run whose state blocked, and as `GateDecision(block)` in
  the typed stream — before this release no gate block was evented anywhere. A retried write counts
  once. The review verdict carries its Blocking-finding count (`mokata progress record-review
  --blocking N`, MCP `blocking=`), and `mokata progress review-status --caught` (MCP
  `review_status`, field `caught`) prints what review caught against what the gates caught in the
  loop, per run and across runs. ⚠ **A verdict without its count reads *not measured*, never 0**,
  and "no review verdict", "nothing caught" and a percentage are three different lines. The figure
  is informational: it never changes ship's exit code, and without `--caught` the output is
  byte-identical.
- **A gate's position survives compaction.** The gates were never at risk — every one reads
  on-disk state — but the model was: after a summary it was not told which run it drives or what
  will decide its next write. A `PreCompact` hook (`mokata-hook pre-compact`) now writes an anchor of
  this session's run position, and on SessionStart `compact` or `resume` the briefing gains a
  re-anchor block for **this session**: the run, the last stage entered, whether an approach, a spec
  and a failing test are on record, **the verdict the gate gives the next implementation write**,
  the overrides in force, and the rule to decide from the record rather than the summary. It says
  whether anything moved since the anchor — unchanged, `MOVED (fields)`, or that no anchor was
  recorded. An unclaimed session, `startup` and `clear` are byte-identical to before.
- **A live repository block in the briefing, and a working set per run.** *"Repo now (live)"*
  carries the branch, ahead/behind and modified/untracked files from one bounded `git status`
  (1.5 s timeout); the configured test command, or *"no test command set — mokata will not guess"*;
  and which of `CLAUDE.md`, `AGENTS.md` and `.claude/rules/` exist. At most 6 lines, and over
  budget it is dropped **first**, with a notice, before anything could cut the gates or the rules.
  `WorkingSet` derives every reference from its owner on each read and persists only what nothing
  else holds — the files a session touched and its notes — keyed to the session's bound run. It is
  surfaced on the `working_set` MCP tool, `mokata progress working-set [--note]`, the re-anchor
  block and the session bundle.
- **One context budget: `settings.context`.** `briefing_tokens` (default 2000, range 200..8000),
  `turn_tokens` (300, 0..2000), `briefing_rules_lines` (12, 0..40), `turn_rules_lines` (4, 0..12),
  `turn_top_k` (5, 1..50) and `live_lines` (6, 0..10; 0 turns the live block off). The defaults are
  the constants that shipped before. **A bad value is refused, not clamped:** the default is used
  and the briefing names the key, why, and the fix (`mokata config set settings.context.<key> <n>`).
  The re-anchor block and the MCP reachability warning are now counted **inside** the briefing
  budget; before this release they were appended after the budget had been checked.
- **A subagent contract.** New SubagentStart and SubagentStop hooks. Each subagent started in a
  pipeline session gets a contract: its session's own run, its type, whether it is read-only
  (`settings.subagents.read_only_types`, default `Explore` and `Plan`) and a depth limit
  (`settings.subagents.max_recursion_depth`, default 1, range 0..3; 0 means no subagents in a run).
  The gate-guard enforces it on the subagent's own calls — a read-only subagent's write is blocked,
  and so is a spawn past the depth — and every refusal is ledgered as `subagent_contract_unhonored`.
  A subagent is asked to end with a **`HANDBACK` report** (status · summary · files · tests · open).
  With no readable report it is sent back **once**; on the second stop it is let go and the gap is
  ledgered, never a loop. A Claude Code that omits the final message has the gap recorded as the
  harness's own and nothing is sent back. A session in no run sees none of this.
- **Session notes, drafted and accepted by a person: `mokata memory harvest`.** Stop, PreCompact
  and SessionEnd each rewrite one draft note per pipeline session from mokata's own record — the
  stage reached, files touched, in-loop catches, subagent handbacks, the review verdict, notes, and
  the model's last message, truncated. The note is bounded to 900 characters and no model is called
  inside a hook. **A draft is not a memory:** `mokata memory harvest` lists the drafts, `--approve
  <id>` saves one as an `episodic` memory through the human gate (it asks, scans for secrets and
  ledgers the write) and `--reject <id>` drops it. A decided draft is not proposed again unless the
  session did more. The briefing says when notes are waiting, inside the budget.
- **`mokata ide`: a read-only review window** (`pip install "mokata[ide]"`, and `/mokata:review-window` from
  inside a session). It shows the live diff of the working tree against `HEAD`, uncommitted and
  untracked files included, updated as the record changes; the diff at **any point in time**, from
  per-write snapshots in a content-addressed, deduplicated, capped store under
  `.mokata/temp_local/snapshots/` (not git's object store) — the BEFORE taken at a session's first
  allowed write to a file, the AFTER at every native write; what each **session** changed, one row
  per session with its run; a branch compare; and a GitHub PR by URL, which refuses a foreign
  `origin` before any fetch and fetches with your own git login, storing no token. `/mokata:review-window`
  opens the window, or re-focuses the running one on the session that asked: one server per
  repository. Started from a session, the server exits after 30 idle minutes; `--foreground` keeps
  it in the terminal. Every section has an empty state, and `mokata ide --demo` serves a SAMPLE
  dataset in which every payload carries `sample: true` and the page shows a SAMPLE banner, so the
  sample can never pass for real data. **Security baseline, tested:** loopback only, with no bind
  option; a per-launch token exchanged at `/pair` for an HttpOnly, SameSite=Strict cookie, compared
  in constant time; the Host header checked on every request and Origin on every POST; a fixed
  static file set under a strict CSP; realpath containment on every read, with `.mokata/` excluded;
  and repository text inserted with `textContent` only. The `[ide]` extra declares `starlette`,
  `uvicorn` and `sse-starlette`, all three of which already arrive with mokata's `mcp` dependency.
- **The minimum Claude Code version is derived and checked.** **2.1.0**, the newest of the hook
  features mokata depends on (tool hooks firing inside subagents). `mokata doctor` raises
  `claude-code-too-old` naming each feature that is off below it, and stays silent when Claude Code
  is absent or new enough.

### Fixed

- **One subagent is one finish, even when mokata's hooks are wired twice.** With the plugin
  installed and `mokata init`'s project hooks also in place, Claude Code runs each hook twice; a
  subagent's finish was recorded twice (measured in a live headless session). It is now recorded
  once. Gate blocks were already counted once per blocked write.

- **Every command-only slash command was missing in current Claude Code.** A plugin command file
  named `skill.md` stops Claude Code from registering the plugin's other command files, so
  `/mokata:version`, `/mokata:tour`, `/mokata:menu`, the review window and every other command
  without a matching Agent Skill answered *Unknown command* (measured on Claude Code 2.1.296: with
  the file present the plugin's commands are not invocable; renamed, they are). The authoring
  command is now **`/mokata:skill-author`**. The review window's command is
  **`/mokata:review-window`**, so it can never meet Claude Code's own built-in `/ide`.

- **A shell write walked around every run-state gate.** The gates returned before reading a Bash
  command, so `sed -i … src/app.py` passed where a `Write` to the same file was blocked. Every
  destination the parser sees now meets **the same run-state gates as a `Write`**, with the same
  verdict and the same message — bare file names and a literal `cd` included. `touch` now counts as
  a write.
- **The event publisher inferred where it left off from the team's table.** It now keeps its own
  high-water mark per (namespace, DSN), keyed by a SHA-256 of the pair so **the DSN never reaches
  disk**, and anchored to the local store's first event so a rebuilt `events.db` starts over rather
  than reading new events as already sent. A team table already holding a higher sequence under
  this actor name — a second machine — no longer hides this machine's events or refuses: the team's
  rows are never asked where this machine got to. A missing, unreadable or foreign mark resumes from
  the start **and says so**. ⚠ **So the first publish after upgrading re-sends from the start**;
  the team table is idempotent on (namespace, event id), so a re-send is a deduplicated insert and
  never a skip.
- **Found by an independent verification of this release, and fixed before the cut.** Each is
  pinned by a test that replays the verifier's own shape:
  - **The shell lane had bypasses, and false refusals.** In two passes, 21 and then 23 command
    shapes wrote `src/foo.py` while a `Write` to it was blocked — newlines and grouping,
    `if`/`for`/`!`, functions, command and process substitution, wrappers (`timeout`, `nice`,
    `busybox`, `bash -c`, `command -p`, `watch`, `uv run`), copying into a directory, `cp -t`,
    `sort -o`, `curl -o`, `git checkout` and its relatives (`checkout-index`, `apply`, `am`,
    `stash pop`, `reset --hard`), `patch`, `gawk -i inplace`, versioned interpreters and inline
    Python, Perl and Deno. All are blocked now. In the other direction, 24 read-only commands were
    refused during a run — `awk` comparisons, a computed `cd`, `xargs grep`, heredocs, `grep '>'`,
    `--version`, a quoted `>` in a test expression — and all pass now.
  - **mokata's own run record is no longer agent-writable, in any session.** An agent tool call
    that would write, delete or move `.mokata/temp_local/state/` is blocked as `own-record`:
    `rm -rf .mokata`, `git clean -fdx`, an appended event, and the same through a variable, a glob,
    braces or another interpreter. Deleting that state removed the run and opened every run-state
    gate; appending a `subagent_finished` event could forge an observed independent review. Reading
    the record stays allowed, and the plans folder a skill writes stays writable.
  - **Read-only subagents:** a delete and a tree-rewriting git command (`git checkout --`,
    `git reset --hard`, the `git -C` and `git -c` forms, `git fetch`, `tar x`) are writes; read
    forms such as `git branch -a`, `git stash list` and `git config user.name` pass.
  - **The re-anchor's next-write line is the gate's own verdict.** It had been derived by a ladder
    that got an open spec amendment, an override in force and a finished run wrong.
  - **A small budget no longer cuts the re-anchor away.** At `briefing_tokens` 200 to 700 the whole
    block was dropped; it now survives, and one larger than the budget keeps its head.
  - **A gate block in a session holding no claim is not credited to another run.** It is still
    policed by the repository's only run; it no longer counts as that run's in-loop catch.
  - **The working set records repository paths only**; outside paths and control characters are
    dropped.
  - **`mokata ide`:** a symlink out of the repository or to a device is never read, and the "now"
    side of a point-in-time diff does not follow a swapped-in symlink; a FIFO cannot hang the
    reader; the PR `origin` check is exact, not a substring (`acme/widgets-evil` and
    `github.com.evil.com` are refused, before any fetch); a ref can never be a git option
    (`-O…`, `--output=`); the launcher's API requires a valid token header and the page cannot be
    framed (`frame-ancestors 'none'`, `X-Frame-Options: DENY`); `/mokata:review-window` and
    `/mokata:brainstorm` match only the whole command, so `/mokata:brainstorm-lite` opens no claim;
    on Linux and macOS a launch takes a per-repository lock, so two at once start one server; and
    switching between
    `--demo` and real data leaves one server and hands out the right link.
  - **The session harvest re-proposed a decided draft after a chat-only turn.** Its digest included
    the model's last message, which changes every turn; it is now taken over the record alone.
- **MCP `duration_ms` was measured with a ~15.6 ms clock on Windows.** Both ends now use
  `time.perf_counter`.
- **git and gh output was decoded with the locale.** Four readers now decode UTF-8, with
  replacement. An AST sweep reds on any new git or gh call that sets
  `text=True` without an encoding.

### Changed

- **An unobserved "independent" review is credited as inline.** `independent=true` on a verdict was
  a claim nothing observed. The ship gate now derives `observed` — a subagent of the run finished
  at or before the verdict — and exposes it on MCP `review_status`. A claim nobody observed still
  ships, as an inline review does, with the message *"review passed (inline — independence claimed,
  but no subagent of this run was observed)"*. A subagent finishing after the verdict does not
  count. A harness that cannot observe subagents reads every review as inline.
- **A review verdict cannot contradict its own Blocking count.** A PASS that raised a Blocking
  finding, and a FAIL that names none, are refused on the library, the CLI and the MCP tool alike,
  so ship can never accept a verdict its own count contradicts. With no count there is no check.
  This was the one practice adopted from a survey of three review guides (Conventional Comments,
  Google's engineering practices, Anthropic's `code-review` plugin, the last used for ideas only
  because it carries no licence statement); the rest were declined with reasons.
- **A shell command mokata cannot read is refused while a run is in progress.** In a session with
  an open or bound claim, a command that may write somewhere mokata cannot place is refused as
  `bash-unreadable`, with the reason and the way out (use Write/Edit, or name the file literally),
  and the refusal counts as an in-loop catch. The shapes refused are the eight parser blind spots,
  plus `find -delete`, `| sh`, `awk` writing and `cd "$D"`. **Reads are never refused.** A session
  in no run sees nothing new here — the `own-record` guard above is the one rule that applies in
  every session. A read-only subagent treats an unreadable command as a write.
- **Containment is on for every gated write the agent makes.** With no workspace supplied, the
  write gate now uses its own two — the process's working directory and the repository its ledger
  lives in — and refuses a write outside both. A destination a person typed at the CLI is not
  contained, so `--out ~/elsewhere.json` still works; the same flow through MCP is contained. One
  named allowance covers writes to a harness's **configuration** (`~/.claude.json`, Claude Code's
  settings, skills, commands and agents, and other harnesses' user directories) and nothing else.
  **`mokata setup`'s config writes** (`.mcp.json`, `settings.json`, `~/.claude.json`) now pass
  SELF-PROTECT and containment before writing; a refusal raises `ConfigWriteRefused` and nothing is
  written.
- **Output density is on by default.** `settings.governance.output_density: false` turns it off.
- **More hooks are wired.** `mokata setup claude` and the plugin now wire `PreCompact`,
  `SubagentStart`, `SubagentStop`, `Stop`, `SessionEnd` and the PostToolUse `run-bind` hook, and the
  gate-guard matcher is `Write|Edit|MultiEdit|NotebookEdit|Bash|Skill|Agent|Task`.
- **`mokata branch-protection-check`: the degraded pass needs corroboration, and four exit codes
  are new.** When the protection endpoint cannot be fully read, the boolean alone no longer passes.
  Exit **3** (degraded pass) now needs a cached full document, at most 24 h old, that agrees; a
  cache MISS exits **4**, a cache that DISAGREES **5**, one TOO OLD **6** and one UNUSABLE
  (corrupt, another repository, no or a future timestamp) **7** — and each of those refuses. The
  cache lives under `$XDG_CACHE_HOME/mokata/branch-protection/` (default `~/.cache/…`), is written
  only after a successful full read, and a `404 Branch not protected` clears it. Maintainer-facing.

### Removed

- `STAGE_PASS` — defined since 0.0.16 and written by nothing; `run_finished` replaces it.
- `SharedEventLog.max_local_seq`, `pointer_is_ahead`, and the publisher's `pointer-ahead` and
  `pointer-stuck` refusals — their cause is gone. `local-unreadable` stays.
- The boolean-only branch-protection pass. Pre-1.0, scaffolding is deleted rather than deprecated.

### For contributors

None of this changes the published package.

- **A release re-run converges from the remotes.** `release.sh` posts a `mokata/release-preflight`
  commit status on the development repository at `HEAD` once all three preflights have passed there
  and master is at origin, and a re-entry skips the preflights only when that status is `success`
  and names exactly `HEAD`. Master already at origin, the release branch already on the mirror at
  this commit, and all four tags already published each skip their confirm. There is no skip flag
  and no environment override, and the cheap gates re-run every time. ⚠ A re-run stopped before
  master was pushed still pays the preflight once: no remote fact can vouch for an unpushed commit.
  Posting the status is a new credentialed write.
- **A closed PR's reason is read from GitHub, not inferred** — branch deleted, closed by an actor,
  or unreadable. A PR closed by a branch deletion whose branch is back now offers a **new** PR
  behind a confirm (`CLOSED-BRANCH-REPUSHED`); an unreadable reason refuses
  (`CLOSED-REASON-UNREADABLE`). The false *"re-push the branch, which re-opens the PR"* is gone.
- **The mirror sync fast-forwards behind a typed yes.** On a diverged release branch,
  `sync-public.sh` reads origin's live head and, when it is an ancestor, offers a commit and a
  fast-forward push — never a force; anything else refuses. The delete-the-branch remedy, which
  closed PR #76 at the 0.0.21 cut, is gone, and the CI wording is derived from the run's conclusion
  (`GREEN`, `RED`, `UNKNOWN`) instead of asserting green.
- **A blocking `macos-latest` leg on the public mirror**, which refuses with exit 1 anywhere else
  (a red, never a skip). The Windows floor leg's record now says it runs on the PR gate, with the
  0.0.21 runs as evidence.
- **`scripts/internal_suite.py`, the internal-tooling suite's recorded local gate.** It derives the
  guarded classes (62 classes, 291 tests on this tree), runs exactly those, refuses on any failure
  **or skip**, and prints one record line for the cut checklist. It is a local gate, not a runner.
- **A weekly order-independence seed on the mirror** (`order-seeds.yml`, Thursdays 04:43 UTC), its
  seed derived from the ISO year and week so it replays, its log uploaded whatever the outcome.
- **One comment-stripping reader** (`tests/_code_lines.py`) replaces ten private copies, and a sweep
  reds on a new one.
- **The mutant drivers' contract grew teeth.** Every windowed driver refuses a non-integer window
  with exit 3 instead of grading everything; `mutate.sh` refuses with exit 8 when a snapshot already
  exists rather than overwriting it, and a run that found the lock busy no longer touches the
  holder's snapshot; a header that claims mutants it never writes reds (three did); and a mutant
  label containing a backtick or `$(` reds, after eleven labels were found running a command
  substitution.
- **Every workflow job that runs the suite installs its requirements**, by a lint over all
  workflows; `quality-at-scale`, both live-database jobs and `real-crg` were missing them. The
  precut runs a touched integration test the way `release.sh` does, and a short file stem that
  would select more than 20% of the suite is dropped for exact tokens. The idempotent-DDL predicate
  had four holes, each closed.

### Re-scheduled

The v0.0.21 notes published three commitments naming **0.0.22**, each with a tracking key.
`B-LIFE-FU` and `REVIEW-LIB-SWEEP` shipped (see *Added*). The third shipped in part:

- **The CI ceiling re-derived from the public mirror.** The v0.0.21 notes said it was, with the
  internal-tooling suite's recorded local gate, re-scheduled to **0.0.22** (tracked as `INTERNAL-ONLY-TESTS-RUN-ON-NO-RUNNER`).
  The gate shipped (see *For contributors*); no stage of this release built the ceiling half.
  **These notes name no new release for it.** Contributor-facing.

### Not in this release

Planned work that did not ship. None was promised in published notes. **These notes name no release
for any of them**: each is tracked, and none has work booked against a release yet.

- **A cross-turn read cache** (`ReadCache`, half of `HP.S6`). Not built, on evidence: it saves
  tokens only if a PostToolUse hook can replace what the model sees, and Claude Code is reported to
  ignore a hook's replacement output for its built-in tools. Building it would have shipped a cache
  that saves nothing.
- **The editing half of `mokata ide`.** This release's slice is read-only by decision
  (2026-10-11). The editor, its go/no-go spikes, the approval-channel threat model and the question
  to Anthropic about `claude -p` move with the editing work.
- **Two Windows-only test skips** (`test_a28`'s symlink/mode case and the floor no-route case),
  which need a Windows host to grade. Contributor-facing.

### Known limitations

- **After a run ships, its spec scope keeps applying.** A session bound to a finished run is still
  policed by that run, and in a repository holding a single run every session is — so a write
  outside the shipped spec's scope is refused as `spec-scope`. Start a new `/mokata:brainstorm` for
  further work; it opens a new claim and binds the session to the new run. This is deliberate:
  letting a finished run release the gates would let an agent end a run to escape them.
- **Read-only subagents are not judged on MCP tool calls.** The gate-guard matcher covers
  `Write|Edit|MultiEdit|NotebookEdit|Bash|Skill|Agent|Task`, so a third-party MCP server's write
  tool can write from an `Explore` subagent.
- **The shell lane reads commands; it does not run them.** A program mokata runs by design —
  `python script.py`, `make`, `npm test` — is not inspected, because policing it would mean refusing
  to run the tests; inline code is in scope, because there the agent is the author. A command mokata
  cannot read is refused while a run is in progress, so a false refusal costs one rephrase. The
  parser remains a heuristic over a Turing-complete language.
- **An agent id outside `^[A-Za-z0-9_-]{1,80}$` gets no subagent contract**, so that subagent is
  not policed as read-only and has no depth limit.
- **A conversational run is bound only when a pipeline was asked for by name.** A brainstorm
  protocol followed in chat with no `/mokata:brainstorm` and no `Skill` call opens no claim, so the
  gate still reports *"no active mokata run — not policed"*. The `Skill` tool's input field name is
  not documented; mokata reads `skill`, `command` and `name`, and an unreadable shape records no
  intent — the old fail-open, never a block on a guess. **Edits made before any run is registered**
  are still invisible to graph freshness's in-harness signal: the query process cannot see Claude
  Code's session id (harness gap #25642), and closing it on mokata's side would mean reversing
  per-session partitioning.
- **`ReadCache` is blocked by the harness**, so per-turn reads are not de-duplicated (see *Not in
  this release*).
- **`mokata ide`'s bounds.** On Windows there is no launch lock (no `flock`), so two simultaneous
  `/mokata:review-window` can start two servers. The snapshot store's first-write index is not locked under
  concurrent writes, and pruning — once the timeline passes 22,000 entries it keeps the newest
  20,000 — can drop a session's BEFORE. Shell writes are not snapshotted (no hook sees their
  result), though the live diff still shows them. The window has not yet been run on a real Mac.
- **The new hook surfaces have not been checked in a live Claude Code session.** The re-anchor after
  a real `/compact`, the subagent contract with a real subagent, the shell lane, the session harvest
  and `/mokata:review-window` are tested by driving the real hook entry points with the documented payloads.
  That is not the same evidence as a session.
- **This release's exit criteria are not all met, and the ones that are not are listed here rather
  than rounded up.**
  1. **A release re-run converging live is not yet demonstrated.** The mechanism is built and
     graded against real git, local bare remotes and a stand-in for `gh`; four GitHub behaviours it
     relies on are owed to the first real run, and this cut is that run.
  2. **The events programme's last three clauses are built; one has a residue.** A ship-completion
     event exists, and review has a caught-at-review rate. A conversational run registers so the
     phase gate binds — when the pipeline was asked for by name (above).
  3. **The `macos-latest` leg exists and blocks; it has not yet been seen to red** when the two
     host-dependent fixes of 2026-10-04 are reverted. That reading needs a push to the mirror.
  4. **Order-independence still stands at nine seeds of ten.** The tenth was run and its result
     could not be read: the tool takes the first test-count line and sums every failure line, so a
     failing test that embeds a whole inner run in its message pollutes the parse. Filed, not fixed.
     The weekly seed job meets the same defect whenever a nested-suite test fails.
  5. **Context discipline: two of four.** One context budget, with no second channel, is met and
     tested. A gate surviving compaction is built and not yet checked in a live session.
     **Per-turn context growth against a 0.0.21 baseline was not measured**, and no pass checked
     that every degraded state names its remedy.
  6. **The IDE criteria were written for an editing IDE and are not met as written.** The slice was
     re-scoped to a read-only window on 2026-10-11. Its server-stack decision is recorded and not
     signed; no performance medians were measured; the spikes moved with the editing work; no
     400,000-line file was opened; there is no bundle to reproduce, because the page is hand-written
     static files. The security cases are tested.
  7. **CI did not run on the development repository during this release**, by the same decision as
     0.0.21: its Actions minutes were not restored, so that criterion is **not meetable**. The
     public mirror's CI runs on every push and every PR.
- **Graph freshness: two classes of edit are still not detected before the answer**, unchanged from
  0.0.21. A source file in no baseline that git will not name — a `.ts` file under an ignored
  directory is the shape — on every platform; and, on Windows only, a same-size content write that
  restores the mtime (`tar -xp`, `cp -p`, `rsync --times`, `touch -r`), because `st_ctime` there is
  the creation time. **On Windows, rebuild the code graph yourself after a restore or a vendor
  drop.** The Windows class is now pinned by a test that reds if it ever closes. Bounds unchanged:
  at most **500** drifted paths hashed per query, at most **5000** deletion records kept.
- **The token estimate has still been measured once.** One live session: **415** API responses,
  **5** calibratable, real output tokens at **1.552×** the `chars/4` estimate — an under-count of
  about 55% if it holds. The budgets are unchanged. Five responses from one session is not a
  distribution.
- **Carried, unchanged.** **TypeScript is an optional extra** (`pip install 'mokata[graph-ts]'`) and
  **plain JavaScript is not covered at all**. **The PostgreSQL floor is enforced and one dimension
  of its evidence is manual** — no live leg has run against a below-floor server, and **PostgreSQL
  16.13** is not a PostgreSQL 14. **The embedder still costs ordering** (**−0.81pp** MRR@10 at
  100,000 items). **The Windows notification sound is called, not verified**, and the Windows toast
  does not exist. **On Linux, an MCP gated write with no audio player makes no sound**
  (`settings.ux.notify_audio false` stops it asking). **`LISTEN`/`NOTIFY` does not survive a
  transaction-mode pooler**; `mokata events` prints which state your DSN is in.
- **The branch-protection degraded pass is bounded, not closed.** Inside its 24 h window, a
  protection detail weakened while protection stays on is invisible — only an administrator can make
  that change, and the window is printed. And a fresh machine cannot cut during a protection
  endpoint outage until one full read has succeeded. Maintainer-facing.
- **The PR gate still takes 26–31 minutes against a target of under 10, and was not measured
  again.** The figures stand from the 0.0.18 cut, with the unit suite at **91%** of the binding leg.
  This release added tests again, so the number has not fallen. Contributor-facing.

## [0.0.21] — 2026-10-05

**The release where governance decisions go on the record — and only that half.** 0.0.21 was
planned as the release in which a mokata run tells the truth about itself from registration to
ship. It ships the record: every governance decision emits a typed event into an append-only local
store, a team can opt in to publishing that stream, mokata measures its own token estimate against
real counts for the first time, and the code graph notices an edit rather than only a commit. **It
does not ship the other half** — one identity per run from registration through ship, a
conversational run the phase gate binds, review as a measurable gate — and *Re-scheduled* and
*Known limitations* name each missing piece rather than calling the programme "partially met".

⚠ **Team mode: event sharing needs team schema v6.** Nothing else does — memory, sessions and audit
keep working on v3 and above. See *Changed*.

### Added

- **A typed event stream.** Governance is now recorded as typed events in an append-only SQLite
  store at `.mokata/temp_local/events/events.db` — local-only in every profile, never committed,
  never synced. The vocabulary is closed at **seven** types (`GateDecision`, `ToolCall`,
  `TokenSpend`, `MemoryOp`, `PhaseTransition`, `ApprovalDecision`, `SecretScanHit`) in a versioned
  envelope. Events are **derived**, not hand-written at call sites: every audit-ledger entry projects
  into the stream as it is appended — 51 of the ledger's 65 kinds map to an event and the other 14
  are declared unmapped with a reason, held total by a sweep rather than a hand-kept list — and MCP
  dispatch, secret-scan hits, phase transitions, review verdicts, token spend and memory reads emit
  their own. ⚠ **Absence is never written as zero:** `duration_ms` is carried where something was
  actually timed (today, MCP dispatch) and is *absent* elsewhere, because `0` would say a decision
  took no time. ⚠ **An event carries identifiers, verdicts and counts — never a subject, a value, a
  diff, a reason's prose or a scanned secret.** `settings.events.enabled` (default on) reaches every
  producer; an unreadable manifest resolves to *on*, because a toggle nobody can read must not
  silently disable an audit surface. No events database is created outside a mokata repository.
- **A clean resume clears the replaced session's state before it loads, and reports what it
  cleared** — including an approval written by a mokata that predates per-session state, which is
  what a repository upgraded from an older release actually has on disk.
- **`mokata events`, and team publishing of the stream.** `mokata events` reports the local store,
  whether publishing is on, what a publish would send, and **whether a live notification can be
  received at all over your DSN**. `mokata events --share` — or the `events_share` MCP tool, which
  proposes and waits for `mokata approve <id>` — publishes new local events to the team's shared
  store. It is **opt-in and off by default** (`mokata config set settings.events.shared true`) and
  treated as egress: every publish goes through the write gate, where the secret scan is a hard
  block an approval cannot override. Measured: an event carrying an AWS-shaped key in a payload field
  is refused with findings and zero rows written; the same path with a clean payload commits. After
  rows land, mokata sends a PostgreSQL `NOTIFY` — a doorbell of identifiers and counts, so a missed
  one is harmless. ⛔ **Nothing in mokata listens for it yet:** the cache it was designed to
  invalidate was removed in an earlier release, so a subscriber would have had nothing to do.
- **mokata measures its own token estimate.** Every budget mokata enforces — the 2,000-token
  bootstrap budget, the handback caps, the savings ledger, the parallel cost estimates — rests on a
  `chars/4` estimate whose margin had never been measured: the calibration record and its `doctor`
  finding existed since 0.0.16, and the one production caller logged the estimate with no real count
  beside it. mokata now reads real output-token counts from Claude Code's transcript through a
  read-only adapter — **counts only, never text** — on the post-tool-use hook, and `mokata doctor`
  reports the running ratio whether or not it is in trouble. ⚠ **Scope, declared:** output side
  only, on responses whose content is entirely text (thinking tokens subtracted); a response that
  also carries a tool call is excluded, never half-counted. A session that never edits a file is
  never sampled. An exact-count adapter calling a token-counting API was **deliberately not built**:
  the mokata process never calls a model. See *Known limitations* for the one measurement so far.

### Fixed

- **The code graph now notices an edit, not just a commit.** Before every graph query mokata unions
  four invalidation signals; the detection logic was correct in all four, and three were wired to
  nothing. In-harness edits were recorded under Claude Code's session id and read under a fresh
  random one, so **no in-harness edit drove a rebuild at all**. And the working-tree signal ran only
  when `HEAD` moved — only when you committed. It now runs on every query, at **9.2 ms**, against the
  **1615 ms** walk the obvious alternative costs.
- **A brand-new source file is seen before it is `git add`ed.** `git diff` cannot report a path git
  has never been told about. One bounded `git ls-files --others --exclude-standard`, **30 ms**.
- **An out-of-band revert, a delete-then-recreate, and a restore that keeps the file's timestamp are
  caught before the answer.** The index had stored each file's mtime and size since it was written
  and nothing compared them. A stat pass over the stored baseline — about **7 ms** over 2,423 paths,
  against **843 ms** to hash them all — now runs on every query, hashing only what drifted. On Linux
  and macOS it also compares `st_ctime`, which userspace cannot set: a `tar -xp`, `cp -p`,
  `rsync --times` or `touch -r` that keeps mtime and size used to read `fresh=True` with an empty
  note, because git's own stat cache trusts exactly those two fields. ⚠ On Windows it still does —
  see *Known limitations*.
- **Edits to files whose names git quotes were invisible.** git quotes a path with an accented
  character, a `"`, a `\` or a control character, and mokata dropped the quoted form — so an edit to
  `café.py` read as fresh. The same blindness was in `mokata ci-check --base`, where a PR touching
  such a path matched nothing and **passed the check green**. Both read NUL-separated output now.
- **The post-answer recheck works after the first query of a session**, reading the persisted
  baseline instead of an in-memory copy only the first query ever seeded.
- **`graph.required` no longer tells you to adopt a graph you have already adopted.** One boolean
  stood for several situations, so a user whose graph was adopted and broken — tool uninstalled,
  wrong venv, a `PATH` that lost it — and a user whose target does not exist both got *"adopt a real
  code graph"*. The reason is derived now and the remedy follows it — adopt, repair (`mokata
  doctor`), or check the target — in the refusal, its roads out and the MCP hint alike. The reason is
  kept **off** the wire, so a model cannot write one into a session to explain away its own refusal.
  ⛔ **Which situations refuse is unchanged**, deliberately — identical for every combination of
  reasons. Changing it is a product decision, and it is not taken here.
- 🔴 **Commands crashed on a narrow stdout.** On a cp1252 stdout (a GitHub Windows runner) or an
  ASCII one (`LC_ALL=C`), `mokata tour` and `mokata release-notes-check` died with
  `UnicodeEncodeError` at the first `−` or `⚠` — and `release-notes-check` is a release gate, so the
  gate crashed while printing its verdict. Every command now degrades the glyph **visibly**
  (`backslashreplace`): `−` tells you which character was dropped; `?` would not.
- **A parallel run that lost its subagent mid-batch reported spending nothing.** The token trail was
  cleared, so `actual_cost` read **$0.0000** for a run that had spent real money and `within_budget`
  returned true for a batch that may have blown its budget first. The trail is now kept and marked
  partial (`accounting_is_partial`), so an honest zero stays distinguishable from an erased one.
- **The `audit_share` MCP tool said "blocked" when it had nothing new to publish** — the word the
  secret-scan refusal uses, with `committed: true` beside it. Status is now derived from one function
  over the publisher's own reasons, on the audit and event surfaces alike.
- **A retrieval wrote every identifier it returned into the audit ledger, unbounded** — ~20 KB for a
  500-item retrieval, in a field read as a short name. It now names at most eight and says how many
  it dropped; dropped, not truncated, because half an identifier is a wrong one.

### Changed

- **Team schema v5 → v6: the shared events table is reshaped to the event envelope.** No mokata
  build had ever written to the v5 table, and its generic columns would have zeroed the two fields
  the envelope keeps distinct from zero. ⚠ **The migration refuses rather than guesses:** a legacy
  events table holding rows is refused by name and left untouched; an empty one migrates cleanly.
  Sharing requires v6, and a pre-v6, unprovisioned or unreadable store gets its own refusal naming
  `mokata team init`. **The global team floor did not move** — a v5 team keeps memory, sessions and
  audit on the upgraded package.
- **`mokata release-notes-check` catches promises that name no version, and states its own
  ceiling.** A promise pointing at whichever release comes after the current one re-targets itself
  at every cut, so it can never be found false. It is now its own red disposition, `UNRESOLVABLE`,
  separate from `UNRESOLVED` (the remedy differs: name a release, or delete the promise), dated by
  the changelog section it sits under. Every run, passing ones included, prints the best exit code
  that invocation could reach — so a bar the tool can never clear is visible before anyone sets it.
- An unreadable or un-hashable source path (a `*.py` symlink to a directory, a mode-000 file) is
  recorded as known-and-unhashable instead of skipped, which rebuilt the graph on **every query for
  the life of the repo**.
- A freshness pass whose in-harness edit records sit under another session's key now **says so**
  instead of reporting a clean tree.

### Removed

- `FreshnessController.for_root` and `govern.graph_required.derive_graph_degraded` — both had zero
  callers. Pre-1.0, scaffolding is deleted rather than deprecated.

### For contributors

None of this changes the published package.

- **A release retry reads the PR's head, not just its state.** One `gh pr view` reads both, the CI
  gate and the merge agree on one commit, and the head is re-read after CI — `gh pr merge --admin`
  bypasses the checks that would otherwise notice a second writer. A closed PR is now *declined*
  or *branch deleted*, and the second's remedy is re-pushing the branch, not bumping the version.
- **The mirror is verified before the sync**, its default branch asked of the remote; an ahead or
  diverged checkout, a dirty tree and local-only tags are refused, and a failed fast-forward is a
  refusal rather than a note followed by a cut from a stale branch. **Cheap release gates now run to
  completion and report once**; the three test preflights stay fail-fast, deliberately.
- **The suite's answer comes from the tree, not the box.** An interpreter that cannot run it is
  refused with exit **2** instead of 146 red results (`CONTRIBUTING.md` documents provisioning); the
  release preflight's venv is on its own `PATH`; a hostile-`PATH` leg proves the suite survives a
  wrong `mokata` first on it. A test reaching a consent prompt on the ambient stdin is caught in the
  suite (about 18 s per run), and an empty computed test list is refused rather than silently
  discovering everything.
- **A hostile-arrangement leg runs the CLI under cp1252 and C-locale stdout on every push** — it
  found the crash under *Fixed* on its first run, and at the cut was itself found grading the
  *installed* package; it now pins the tree, with a control that fires. It is a second instrument,
  not a Windows runner. **`scripts/shuffle-order.py`** runs the suite in a seeded, replayable module
  order and alphabetically, and reports the difference both ways — a finding tool, not a gate.
- **The full live-PostgreSQL suite was run** against a real PostgreSQL 16.13: 131 tests, green.

### Re-scheduled

One commitment published in the v0.0.20 notes named **0.0.21** and is not in it.

- **The sub-10-minute PR gate.** Published against **0.0.21** in the v0.0.20 notes and not built in
  it — the fourth release in a row. **These notes name no new release for it:** a target nobody has
  booked work against is not a schedule, and printing one would make it a promise.
  Contributor-facing; *Known limitations* has where the number stands.

### Not in this release

Three pieces of planned work did not ship. None was promised in published notes, so they are
listed here rather than as re-scheduled commitments — but each still names the release it is
owed in, and that release is checked against the plan before this one could be tagged.

- **A run that holds one identity from registration through ship, and a conversational run the
  phase gate binds.** Re-scheduled to **0.0.22** (tracked as `B-LIFE-FU`). The first depends on the event schema, which only
  arrived in this release; the second's structural half collides with the gate's rule that it acts
  only on a positive trigger, and is not small.
- **Review as a thin gate with a measurable caught-at-review rate**, with the status-line work.
  Re-scheduled to **0.0.22** (tracked as `REVIEW-LIB-SWEEP`).
- **The internal-tooling suite's recorded local gate, and the CI ceiling re-derived from the public
  mirror.** Re-scheduled to **0.0.22** (tracked as `INTERNAL-ONLY-TESTS-RUN-ON-NO-RUNNER`). Contributor-facing; it does not affect the published package.

  ⚠ Why these three are absent, stated rather than implied: building them on the way out meant
  writing three stages of code into a release cut the same day, with no way to run a test on them.

### Known limitations

- **Graph freshness: two classes of edit are still not detected before the answer.** Since 0.0.16
  mokata has published that *"every graph query front-runs a freshness check; a known-stale graph
  rebuilds before it answers (never serves stale structure)."* Re-measured in this release, that is
  **still not fully true** — less untrue than before, and for a different reason:
  1. **A source file in no baseline that git will not name** — never indexed at cold start (which
     indexes `.py` only) *and* excluded by `.gitignore`, so git skips it too. A `.ts` file under an
     ignored directory is the shape. Every platform. Closing it means indexing the full polyglot set
     at cold start or walking ignored trees — the repository-size cost this check exists to avoid. A
     trade, not an oversight.
  2. **On Windows: a same-size content write that restores the mtime.** `tar -xp`, `cp -p`,
     `rsync --times`, `touch -r` — every vendor drop and every restore — move neither mtime nor size,
     and git's stat cache trusts exactly those two fields, so both pre-answer signals are blind
     together: a real edit to a tracked, indexed `.py` reads `fresh=True` with an **empty note**, the
     same representation as a clean tree. Closed on Linux and macOS by `st_ctime` (measured on an
     `os.utime` restore and a real `tar -xp`: mtime no, size no, ctime yes). On Windows `st_ctime` is
     the *creation* time and does not move on a write, so the class survives there. **On Windows,
     rebuild the code graph yourself after a restore or a vendor drop.**

  **Two bounds are disclosed, not left unbounded** — costed notes on the answer, never a block: at
  most **500** drifted paths are hashed per query and the rest are *rebuilt* unconfirmed (a redundant
  rebuild, never a missed edit); at most **5000** deletion records are kept, the oldest dropped and
  **named**, after which a byte-identical recreate of a named path is outside every signal.
  **The cold-start walk seeds the baseline; it is not a detector.** It reports only after a query
  persisted the index without its state — one cancelled mid-rebuild (Ctrl-C, a cancelled MCP call)
  or two running concurrently. Plan around three signals plus the drift pass, not four detectors.
  **In-harness edit records are not seen before a run is registered:** the hook has Claude Code's
  session id and the query process cannot see it (a Claude Code harness gap, #25642). The
  working-tree and code-anchor signals still cover those edits, and the pass says so rather than
  reporting a clean tree.
  *(Quantitatively: **2 classes** undetected before the answer — non-`.py` source under a gitignored
  path on every platform, and a same-size mtime-preserving write on **Windows only**. In-harness
  edit records blind until a run is registered. Warm path: ~39 ms of bounded git plus a ~7 ms stat
  pass over 2,423 indexed paths, against 843 ms for a content-hash walk. Bounds: ≤500 drifted paths
  hashed per query, ≤5000 deletion records retained.)*
- **This release's exit criteria are not all met, and the ones that are not are listed here rather
  than rounded up.**
  1. **CI did not run on the development repository during this release, and that is not a backlog
     item — the event that would have closed it was removed by decision.** The criterion that the
     development repository runs its own suite on a push is **not met and not meetable**: its
     Actions minutes were not restored. ⚠ **What remains true, in the same breath:** the public
     mirror's CI runs on **every push and every PR**, so the public suite and the Windows legs at
     the cut are unaffected. What is gone is CI on the development repository *during* the build —
     why Windows failures arrive late, and why the hostile-arrangement leg exists to buy back two
     of their causes.
  2. **The events programme's first criterion was amended during this release, and the original is
     kept beside it.** It read *"every governance decision emits a typed event carrying duration and
     real token usage."* Measured, the first clause was met and the second was not. The amended
     form — a typed event per governance decision; `duration_ms` where it was **measured** and
     absent, never zero, where nothing was timed; token spend as its own typed event with estimate
     and measurement kept apart — is what shipped, and every clause of it is tested. A per-event
     usage field was declined: a slot almost no producer can fill teaches a reader to treat absence
     as noise. The precedent for amending by recording rather than quietly rewriting is 0.0.18's
     PR-gate criterion, closed by publishing the number it missed by.
  3. **Three planned stages did not ship, and the events programme stands at one of its four
     criteria.** The three missing ones, by name, because *"partially met"* is the collapse this
     programme exists to prevent:
     - **A run does not yet hold one identity from registration through ship.** There is no
       ship-completion event; entering the ship stage is recorded only by the CLI, with no MCP
       path; and the stage-pass event is **defined and never written**. A run finished outside that
       one CLI command never records its completion time.
     - **A conversational protocol run still does not reliably arm the phase gate.** Registration is
       instructed by skill prose, pinned so the instruction cannot silently vanish; it is not
       structural, and the fail-open survives. Skip the instruction and the gate correctly reports
       *"no active mokata run — not policed"*.
     - **Review is not yet a thin gate with a measurable caught-at-review rate.**

     ⚠ **What did ship, and should not be understated:** the typed event stream; the ledger-kind
     register, held total over the tree by a sweep rather than by a list; the `events.enabled`
     toggle, which now actually reaches every producer; and the first real-PostgreSQL measurement
     of the shared event log.
  4. **The suite's order-independence was searched over nine arrangements against a target of ten,
     and none of the nine found an order-dependent test.**
     `scripts/shuffle-order.py` is built, tested, replayable by seed, and runs the alphabetical
     baseline alongside the shuffle so the report is the **difference** both ways — a test that
     fails only alphabetically is a residue the alphabet *creates*, and a shuffle-only tool would
     never see it. ⛔ **The instrument is not the search.**
     Seeds 23, 37, 41, 59, 67, 73, 89, 97 and 101 each ran the whole suite twice (about 8,480
     tests, ~23 minutes a seed) and failed the same set in both orders. The tenth seed's result was
     overwritten by a re-run rather than failed, so it is not counted. Nine samples are a search,
     not a proof.
- **The token estimate has been measured once.** One live Claude Code session: **415** API
  responses, **5** of them calibratable (almost every response in an agentic session carries a tool
  call), with real output tokens at **1.552×** the `chars/4` estimate. If that holds, `chars/4`
  under-counts mokata's dense prose by about 55%, and every budget enforced against it is enforced
  against a floor it does not hold. **The budgets are unchanged in this release.** Five responses
  from one session is not a distribution, and it is not presented as one.
- **The event publisher infers where it left off from the team's table, not from its own record** —
  the highest sequence its actor name has published. A second machine under the same
  `$MOKATA_ACTOR`, or a rebuilt local `events.db`, is therefore **refused by name**
  (`pointer-ahead`, `pointer-stuck`, `local-unreadable`) instead of reporting *"nothing new"* while
  publishing nothing. The refusals are not the fix; a high-water mark kept locally is, and it is not
  built. `LISTEN`/`NOTIFY` also does not survive a transaction-mode pooler; `mokata events` prints
  whether notifications are deliverable, cannot be received, or unknown.
- **Carried from 0.0.20, unchanged unless noted.** **TypeScript is an optional extra**
  (`pip install 'mokata[graph-ts]'`); without it the graph is quietly incomplete on a TypeScript
  repository, and **plain JavaScript is not covered at all**. **The PostgreSQL floor is enforced and
  one dimension of its evidence is manual** — no live leg has run against a below-floor server; this
  release's run against **PostgreSQL 16.13** shows team mode works against a real server and is
  still not a PostgreSQL 14. ⛔ Not "enforced and verified". **The embedder still costs ordering**
  (**−0.81pp** MRR@10 at 100,000 items; recall is closed). **The Windows notification sound is
  called, not verified**, and the Windows toast does not exist. **On Linux, an MCP gated write on a
  machine with no audio player raises the banner and makes no sound** (`settings.ux.notify_audio
  false` stops it asking). **#28 closes on "you can tell", not "the gate blocks"** — the same
  fail-open as the second missing criterion above; `mokata init --yes` wires the hook that refuses.
- **A release can still proceed on a branch-protection read it could not fully corroborate.**
  Restoring full verification was carried into 0.0.21 and was not built in it either; the exemption
  is now four releases old, and the shipped refusal now names 0.0.22 as its expiry. Maintainer-facing.
- **The PR gate still takes 26–31 minutes against a target of under 10, and was not measured
  again.** The figures stand from the 0.0.18 cut, with the unit suite at **91%** of the binding leg.
  This release added tests again — one new guard alone costs about 18 s per suite run — so the
  number has not fallen. Contributor-facing. See *Re-scheduled*.

## [0.0.20] — 2026-09-17

**The release that closes a promise it made four releases ago, and stops a remedy from lying.**
0.0.16 disclosed that the FTS lexical tier ranked *worse* than the keyword floor it replaced and
scheduled the repair for 0.0.17. It was absent from 0.0.17, 0.0.18 and 0.0.19. **It is here, and it
is retired on a measurement rather than on a claim** — which matters, because retiring it on a claim
is precisely how it came to be disclosed in the first place.

### Added

- **The code graph reads TypeScript.** `mokata defs`, `callers`, `imports` and the blast radius now
  answer from `.ts`, `.tsx`, `.mts` and `.cts` files in the same index as your Python, with real
  call and import edges rather than a grep. It is an **optional extra**, not part of the base
  install: `pip install 'mokata[graph-ts]'` adds it, mokata **auto-detects** it, and — this is the
  half that makes an optional parser safe — `mokata doctor` **says which state you are in**. A repo
  with TypeScript and no parser is told its graph answers are *incomplete*, because an answer that
  looks fine is worse than one that is missing. ⚠ Plain JavaScript (`.js`, `.jsx`, `.mjs`, `.cjs`)
  is **not** covered — a different grammar this release does not ship. See *Known limitations*.
- **`mokata doctor` notices a capability chain that predates an embedded provider, and proposes the
  fix.** A `code_graph` chain committed before the embedded AST provider shipped names external
  tools and the grep floor, and nothing ever re-offered the AST provider to it — so a repo whose
  chain read `neo4j → ripgrep → grep` lost Neo4j at 0.0.18 and landed on **grep**, while the AST
  floor (no install, real call/import edges) sat right there unwired. The removal notice could say
  *"the canonical graph already answers here"* and be true about mokata and false about your repo.
  A new `graph-floor-unwired` warning names the gap and the one command that closes it. **It never
  edits your chain** — the manifest is yours, so doctor proposes and `mokata reconfigure --add`
  previews and asks. A repo with no Python is told nothing, because a provider that would answer
  nothing there is not advice.
- **An unreadable PostgreSQL version is now its own answer.** The supported-version floor has four
  outcomes, not three: below-floor, at-floor, and *"mokata could not read this server's version, so
  the floor was NOT checked on this connection."* Before, an unknown version and a checked-and-fine
  version shared one silence — so a connection where the check never ran looked exactly like one
  where it passed.
- **Import edges carry their kind.** The embedded graph now distinguishes a value import from a
  type-only one (`import type {…}`, and `if TYPE_CHECKING:` in Python), so a blast radius can
  include a type dependency while `imports` answers about runtime edges. The on-disk cache is
  versioned; an older cache is dropped rather than guessed at.

### Fixed

- 🔴 **mokata was not durable on WAL, on any build whose `SQLITE_DEFAULT_WAL_SYNCHRONOUS` is
  `NORMAL`.** `PRAGMA synchronous` has two compile-time defaults — one for a rollback journal, and
  a separate one that governs the connection **once the database is in WAL**. mokata's own WAL
  switch is therefore what moved the store off `FULL`, and `memory/_sqlite.py` had declared the
  guarantee (*"Deliberately NOT set … so the default (FULL) stands"*) without ever writing it.
  Measured on the same commit: `FULL` on Debian sqlite 3.37, **`NORMAL` on pyenv py3.13 / sqlite
  3.51**. The trade it silently accepted — losing the last committed transaction on power loss —
  is one mokata explicitly refuses, on writes a human approved (P2). Now set explicitly at the one
  connection factory, graded by a test that hands the factory a connection already on `NORMAL` so
  it can never again pass by inheriting a generous build.
- **`memory/_sqlite.py` and `backends.py` claimed that the last close removes the `-wal`/`-shm`
  sidecars.** It checkpoints — so the `.db` alone is complete and a copier loses nothing — but
  whether the files are unlinked belongs to the libsqlite3 build, and on some builds they survive.
  The docstrings now say what is true on every build. Two test instruments had encoded the
  file-count claim as if it were mokata's; they now assert completeness and read each store's
  committed content, which also catches a write still buffered in an un-checkpointed `-wal` that
  the byte comparison never could.
- **The version-parity test asserted a fact about the machine.** `test_matching_version_setup_adds_
  no_parity_noise` ran the real setup against whatever `mokata-mcp` happened to be first on `PATH`,
  so it failed for the environment rather than for the property — reliably on the machine releases
  are cut from, which is backwards for a release gate. It now constructs the matching pair, with a
  companion test proving the MISMATCH arm still fires.

- 🔴 **The code graph answered from your dependencies' source.** On any JavaScript or TypeScript
  repository the shipped graph floor walked straight into `node_modules` — which holds file
  extensions mokata already indexes — so `defs`, `callers` and every blast radius named files you
  do not maintain, and a symbol that exists **only** inside an installed package was answered as
  though it were yours. The walker's own docstring had described the harm since it was written; its
  only detector was a nested `.git`, and an npm package does not have one. The prune now reaches
  every walker in the tree from **one** declaration that sits beside the file extensions it belongs
  with. ⚠ Go's `vendor/` and Rust's `target/` are deliberately **not** pruned: `vendor/` is
  hand-maintained source in some repositories, and pruning it would silently delete a user's own
  code from their own graph — the same harm, in the direction nobody notices.
- 🔴 **A failed checkpoint told you to check your disk, whatever had actually gone wrong.** When
  mokata could not write a crash-safety checkpoint it printed *"retry a save once the disk/
  permissions recover"* — a diagnosis it had never made. The exception was caught and thrown away,
  so the same sentence fired for a real permission error and for a bug in mokata's own code. It now
  names the failure's **type** and says which of the two it is: a filesystem refusal still points at
  permissions and disk; anything else says plainly that nothing on your machine needs fixing and
  points at the issue tracker. ⚠ The exception's **text** is still never shown — it routinely
  contains a path, and a diagnostic may not leak your directory layout — so what you get is the type
  and, for an I/O error, its `errno` symbol, which is what a bug report needs anyway. And the notice
  is still once per moment, but the **count** is not: `mokata doctor` now tells you how many times a
  checkpoint failed, so a session that failed a hundred times no longer reads like one that failed
  once and recovered. *(Reported as OSS #67 and #68.)*
- 🔴 **`mokata spec amend` could hang forever, and on the MCP surface it timed out at 60 seconds.**
  When an amendment WIDENS scope, mokata re-runs the blast-radius lens over the newly-authorized
  targets — and that lens had **no clock at all**. It queries the code graph once per target, and on
  a repository with no structural graph each query walks the corpus: **measured at 7.1 s for one
  target and 14.6 s for three on a 3,000-file checkout**. So a widening amendment on a real
  repository ran past the MCP surface's 60-second budget (which returned a bare *timed out*), and on
  the command line — which bounded nothing — simply never came back. ⚠ **The slow path is the
  degraded path**, which is why it bit hardest when you could least diagnose it: the lexical floor
  is what you are on when the graph is unreachable. The lens now has a **20-second budget**, a third
  of the MCP surface's, so mokata's own answer always arrives first. ⛔ **It still fails closed** —
  an unknown blast radius on a widening amendment is refused, never approved as though the lens had
  run and found nothing — but the refusal now *arrives*, says the lens ran out of time rather than
  broke, and names the way out: widen less, or override deliberately. When the repository is on the
  lexical floor it says so and points at the provider to install, which is the fix that makes the
  lens near-instant. *(Reported as OSS #66, #69, #70 and #73.)*
- 🔴 **A prompt that nobody could answer said "aborted", as though someone had.** With no terminal —
  in CI, in a hook, under an agent harness — `mokata gate override`, `mokata approve`,
  `mokata spec amend`, `mokata upgrade` and the degraded-evidence prompt all declined and reported
  it in the words of a human decision, without naming the flag that answers them. They now say
  which of the three it was: you declined, nobody was asked (with `--yes` named inline), or stdin
  closed with the question open. ⚠ **And the audit ledger recorded the fabrication too** — a
  no-terminal run was written down as `declined / human declined`, which is the record an auditor
  reads long after the terminal is gone, and mokata's rule-learning read it as a human pushing back
  on the pattern. Those rows are now `unanswered`, and rule-learning ignores them. `mokata spec
  amend` gets the loudest fix, because its decline leaves the run regressed with development writes
  blocked: it now prints **both** ways out. *(Reported as OSS #66.)*
- **`mokata test` and `mokata review` shared one blind spot, and mokata had told them to.** A test
  written against an acceptance criterion proved the *producer* populated a value while the code
  that consumed it read a different field — and the reviewer, re-running that same suite, inherited
  the gap. Two changes, both at the instruction: `test` now requires each criterion to be asserted
  **where the value is read**, and to be fed the boundary of its own inputs — empty, **zero and
  other falsy-but-present values**, absent versus present-and-empty, a hostile key. That is the
  approved criterion actually tested, not new scope, and the rule that used to call it scope creep
  said so out loud. `review` now treats the test suite as the builder's claim in executable form:
  it must open a real consumer of each changed contract, and name one input class the tests never
  feed. ⚠ Inventing a criterion is still forbidden — the scope rule was narrowed, not removed.
  *(Reported as OSS #65.)*
- 🔴 **`mokata reconfigure --remove` could not unwire a provider it had itself wired.**
  `--add pgvector` put it in your memory chain; `--remove pgvector` reported *"no changes — your
  setup already matches. Nothing written."* and left it there. `--add` picked its candidates from
  the tool catalog and `--remove` picked its own from a different list, so **anything mokata knows
  but the setup wizard does not offer could be wired and never removed.** Both commands now share
  one rule — *removable = wired, and not one of the always-present local floors* — and the floor set
  is read off the profile rather than kept beside it. `--remove grep` is unchanged.
- **The gate that refuses an edit on a degraded code graph now MEASURES the degradation instead of
  reading it.** The refusal turned on a boolean written into the session by the model driving it. It
  is now derived at the moment of refusal from the graph itself, and when the two disagree the
  refusal says so.
- **A removed channel stops being answered as a typo.** `mokata migrate obsidian` exits 1 with the
  removal notice — where your data is, and the one command that brings it across — while a genuine
  misspelling still exits 2 with argparse's *"invalid choice"*. *Existed and is gone* and *never
  existed* are different answers, and they now differ in wording **and** in exit code.

### Ranking

- 🟢 **THE FTS/BM25 RANKING REGRESSION IS FIXED, AND THE DISCLOSURE PUBLISHED SINCE 0.0.16 IS
  RETIRED ON THE MEASUREMENT BELOW.** The defect was that `normalize_lexical_scores` scaled each
  engine's scores against the best score *in its own result set*, flattening exactly the gap that
  would have ranked a mid-pack answer. **The repair separates the two jobs the tier was conflating:
  FTS5 SELECTS the candidates and Jaccard SCORES them.** On the **100,000**-item benchmark, two
  independently seeded corpora, same probes and same code:

      arm                  before            after            Δrecall    ΔMRR
      A: jaccard (floor)   0.5000 / 0.8334   0.5000 / 0.8334    0.00      0.00
      B: fts               0.4444 / 0.7258   0.5000 / 0.8528   +5.56    +12.70
      C: +vector           0.4306 / 0.7235   0.5000 / 0.8253   +6.94    +10.18
      D: +expansion        0.7639 / 0.7235   0.8333 / 0.8253   +6.94    +10.18
      B+expansion          0.7778 / 0.7258   0.8333 / 0.8528   +5.55    +12.70
      B+expansion (full)   0.7778 / 0.7258   0.8333 / 0.8667   +5.55    +14.09

  **The FTS tier now MEETS the keyword floor on recall and beats it on ordering.** The disclosed
  regression — −5.6pp recall, −10.8pp MRR at 100k — is measured closed.

  ⚠ **The repair applies to BOTH lexical paths**, and that is not tidiness: the tier has two
  implementations, and scoring only one of them would have made mokata's answer depend on whether
  the backend can nominate its own candidates.

  ⚠ **The vector tier's ordering cost is NOT closed and is not being quietly folded in.** See
  *Known limitations*.

### Re-scheduled

One commitment published in the v0.0.19 notes named **0.0.20** and is not in it. It is named here
with what it was promised for, where it lands, and why.

- **The sub-10-minute PR gate.** First promised at **0.0.18** and carried by two releases since
  without being built; the second of those moves is what put it in this one, and it is absent from
  this one too:
  **the sub-10-minute PR gate is re-scheduled to 0.0.21**.

  ⚠ That is the third move of the same item, so the
  reason is stated rather than implied: the target cannot be reached by trimming around the edges,
  because a single step — the unit suite — is **91%** of the binding leg, and this release again
  added tests rather than removing them. Reaching it means cutting inside the suite, which is a
  piece of work in its own right and has never been booked as one. Contributor-facing; it does not
  affect the published package.

  ⚠ **The history above is described rather than quoted, and that is deliberate.** An earlier draft
  recited each past move in its published phrasing, and the resolver correctly read every one of
  them as a live promise about a release that has already shipped. A line that reads like a
  commitment in a shipped file **is** one, whatever the author meant by it.

⛔ **The ranking repair is deliberately not in this section.** It was published against this slot
and it shipped in this release — see *Ranking*. A section that listed it would be disclosing a slip
that did not happen, which is the same failure as hiding one.

### Known limitations

- **TypeScript support is an OPTIONAL EXTRA, and without it the graph is quietly incomplete on a
  TypeScript repository.** The base install carries no TypeScript grammar; `pip install
  'mokata[graph-ts]'` adds two packages, about **5.1 MB** installed. Without them mokata indexes
  your Python and skips your `.ts`/`.tsx` files — `mokata doctor` says so, and that notice is the
  only thing standing between you and an answer that looks complete. **Plain JavaScript is not
  covered at all**, extra or no extra: `.js`, `.jsx`, `.mjs` and `.cjs` need a different grammar
  this release does not ship, and handing them to the TypeScript parser to widen the headline would
  have meant reporting whatever came out. Resolution is by name — `x.y()` resolves to `y` — the
  same model, and the same limitation, as mokata's Python graph.
- **The PostgreSQL floor is ENFORCED, and one dimension of its evidence is manual.** Unchanged from
  0.0.19, and the reason is now stronger rather than weaker: the CI legs written to retire this
  sentence — a real below-floor server on a runner — **have still never executed**. The WARN and
  REFUSE arms, the date arithmetic and the version detection are covered by the automated suite;
  what CI cannot do is run them against a server, so the live legs were executed by hand against
  **PostgreSQL 16.14** and a genuinely below-floor server — a real PostgreSQL 14 — was never used.
  ⛔ Nothing here should be read as "enforced and verified", and retiring this because the legs are
  now *present* would be the defect this release exists to close.
- **Adding the embedder still costs ordering, and only the recall half of that disclosure is
  closed.** Against the Jaccard keyword floor on the **100,000**-item benchmark, the vector tier now
  costs **0.00pp** recall (it cost **6.94pp**) and **−0.81pp** MRR@10 (it cost **−6.3pp**). The
  recall half is closed; the ordering half stands and is not being folded into the line above it.
- **A release can still proceed on a protection read it could not fully corroborate, and that
  exemption is now three releases old.** When GitHub's branch-protection endpoint is unreadable,
  `branch_protection.py` has a third state that passes **only** on positive corroboration, prints
  the assurances it did not obtain, and exits **3** so an untaught caller reads it as a refusal.
  Restoring FULL verification was assigned to this release and **neither candidate mechanism was
  built**, so the constant naming the release now names the next one. Nothing has been released on
  a degraded verdict yet; the exemption is armed, not spent. Maintainer-facing — it does not affect
  the published package.
- **The Windows notification sound is CALLED, not verified.** CI grades that
  `winsound.MessageBeep` is invoked with the right flag on Windows. No human has heard the result,
  and no headless runner can. The visual toast on Windows does not exist at all. Treat the arm as
  wired and unproven.
- **On Linux, the notification's *sound* needs a sound stack — and if there is none, and no
  terminal to ring, you get the banner and no audio.** mokata tries `canberra-gtk-play`
  (`libcanberra-gtk3-bin`), then `paplay` (`pulseaudio-utils`); on a terminal it falls back to the
  bell, which needs nothing. The uncovered case is an **MCP gated write on a box with no audio
  player**: an MCP server has no TTY, so there is no bell to fall back to. mokata raises the
  banner, names the degrade once, and tells you which package to install — it does not pretend to
  have made a sound. `settings.ux.notify_audio false` stops it asking. macOS is unaffected.
- **The PR gate still takes 26–31 minutes against a target of under 10, and this release did not
  measure it again.** The figures stand from the 0.0.18 cut: **1556 s**, **1791 s** and **1872 s**
  wall clock over three mirror runs, with a single step — the unit suite — at **91%** of the
  binding leg. This release added tests, so the number has not fallen. Contributor-facing only.
  See *Re-scheduled*.
- **#28 closes on "you can tell", not on "the gate blocks".** An unregistered run is still allowed
  through the phase gate. What 0.0.19 fixed is that the allow no longer reads as an approval: you
  are told, once per session, that the gate is not enforcing. If you need it to refuse, wire the
  hook — `mokata init --yes` does that for you, and `mokata doctor` reports the state.

## [0.0.19] — 2026-08-23

**The release that grades its own promises.** 0.0.18 went to PyPI carrying five commitments
against a release whose scope had been replaced, and every check in the repo was green — because
every check asked whether a promise was still *printed*, never whether it was still *true*. This
release builds the check that asks the second question, keeps the one commitment that had a real
date attached to it, and publishes a **Re-scheduled** section for the two that moved. It also
gives three silent decisions a voice: an init that wired nothing, a gate that allowed an
unregistered run, and a transport read that could hang forever without raising anything.

⚠ **`mokata init --yes` now writes to your harness.** See *Changed* — if you script it, read that
entry before upgrading.

### Added

- **The PostgreSQL ≥ 15 floor is enforced, at the slot it was published against.** mokata now
  reads the server's major version off the connection it already opens (`PQserverVersion`, a
  memory read rather than a round trip) and **WARNs before 2026-11-12 and REFUSEs after it** —
  PostgreSQL 14's own upstream end-of-life. The two halves differ in **connectedness**, not in
  volume: WARN connects and carries the notice; REFUSE does not connect, degrades to the local
  SQLite store, and says so. There are **four** outcomes and not two — below-floor, at-floor and
  version-*unknown* are different facts, and an unreadable version is neutral on every date. A new
  failure class, `FAILURE_PG_FLOOR`, carries a remedy no other class points at: upgrade the
  server. The check rides `ensure_schema`, the one seam every runtime Postgres consumer connects
  through, so no local-only command opens a connection to find out.
- **A release promise must still RESOLVE, not merely still appear.** `mokata release-notes-check`
  now grades every published schedule in a shipped file against the plan that owns the release it
  names. Three exit codes, because there are three answers: **0** the notes are right and every
  schedule resolved, **1** a promise no longer resolves, **2** *not checkable from here* — the
  honest answer for the shipped package, whose reader cannot see the maintainers' planning tree.
  **2 is not a pass**, and nothing treats it as one.
- **The two repositories' tag sets are checked against each other before a cut can proceed.** The
  dev tag `v0.0.18` was never created: PyPI had the release, the mirror had its tag, the GitHub
  Release had its signed assets, and this repository's tags stopped one short — for four weeks,
  green. The check runs in the *next* cut's preflight, whatever the last run did, and again after
  the tag step. Its first run found `v0.0.4` — absent here and published by the mirror for
  fifteen releases, unnoticed — and stopped the cut until it was reconciled. There is no
  waiver.
- **`release.sh` can be run twice.** A failed cut is retried, not hand-finished. Seven steps were
  non-idempotent and the decisive one was never the push — the preflight tag guard refused at step
  zero, so any run that had ever tagged made every later run impossible. The release branch is now
  **reused**, and no force appears anywhere in either script: forcing republishes a byte-identical
  tree under a new SHA and throws away the CI result the merge is gated on.
- **`mokata init --preview` previews the write it precedes.** The dry run described three files of
  the eighty-five a `--yes` run writes. It now renders the harness plan through the same renderer
  the wiring itself uses, and a test runs the real init into one tree and the dry run into another
  and grades the rendered text against the files that actually landed.
- **Windows gets a notification sound** — `winsound.MessageBeep`, standard library, no dependency.
  See *Known limitations*: the call is made and graded; nobody has heard it.
- **Every CI job has a ceiling, and every ceiling is derived.** Thirteen of nineteen jobs across
  ten workflows had no `timeout-minutes` — including every job in `release.yml`, where a wedge
  holds the logs of the build that is publishing the artefact. Four dispositions, not two: a
  reusable-workflow call *cannot* carry the key, and a ceiling that cuts nothing is INEFFECTIVE
  rather than covered.

### Changed

- **`mokata init --yes` wires your harness, and that is a behaviour change for scripted callers.**
  It writes `.claude/commands/`, `.claude/skills/`, **`.claude/settings.json`** and **`.mcp.json`**,
  and it **spawns a `mokata-mcp --version` subprocess** for the handshake and version-parity probe.
  If you time, sandbox or network-isolate a scripted `init`, this is new work inside it. Reversal
  is `mokata unsetup claude --scope project`. The rule the change enforces is that an init either
  wires the harness **or says the gate is not enforcing** — never neither, and the state is
  measured rather than assumed, in three renderings (enforcing / not wired / unverifiable).
- **An unregistered run no longer passes the gate in silence.** It is still *allowed* — that floor
  is an argued design decision and it did not move; not one of the twenty decision-table verdicts
  changed. What changed is that you are told once per session that the seatbelt is off. mokata also
  refuses to state its own condition as a fact it does not have: a checkpoint it merely could not
  read is reported as unverifiable, not as absent.
- **Seventeen documentation files were corrected against the code.** `docs/changelog.md`, in the
  published navigation, had **0.0.14** as its newest entry while 0.0.18 shipped — four releases
  missing, including 0.0.18's "your MCP server cannot start" notice. Nine sentences across seven
  files still said `mokata init` does not touch Claude Code, which `--yes` has done since this
  release, and the canonical install path told you to expect a line from the wrong command.

### Fixed

- **A code-review-graph server that goes quiet no longer wedges the MCP server** (#45, #46, and the
  hang half of #53). The stdio transport wrote a request and then read with nothing bounding it.
  The bounded read now has one implementation used by both stdio clients, with four named outcomes
  (answered / timeout / closed / error), and a timed-out session is **terminated, reaped and
  dropped** — the request was written and the reply never read, so the process is desynchronised
  and must not be reused. `CrgTimeout` is a *sibling* of `CrgUnavailable`, never a subclass, so
  "it broke" and "it is hanging" cannot re-collapse into one fact.
- **A TTY-less decline leaves something to approve** (#53, second half). `read_yes_no` returned
  `False` for two facts with opposite remedies — *a human was asked and said no*, and *no human was
  ever asked*. Off a TTY, `mokata spec emit` declined, staged nothing, and parked the run with
  nothing for `mokata approve` to redeem. The two answers are now distinguishable and the refusal
  says which one it is.
- **The 105 internal-only tests execute on a runner that has their subjects.** `skipUnless(exists(X))`
  gave "X is correctly absent" and "this graded nothing" the same colour, and a development tree
  that had *lost* a file had no representation at all. Three states now: GRADED /
  ABSENT_BY_DESIGN / UNDECIDABLE, paired with whether the tree is DEV, MIRROR or INCOHERENT.
- **A worktree's `.git` was not excluded from the public mirror at all.** The one control on the
  public/OSS boundary read `--exclude='.git/'`, and rsync reads a trailing slash as *directories
  only* — while in a linked worktree `.git` is a regular **file** holding an absolute path into the
  maintainer's own tree. Every stage of this release was built in a worktree.

### Re-scheduled

Two commitments published in the v0.0.18 notes named **0.0.19** and are not in it. Both are named
here with what they were promised for, where they land, and why.

- **The FTS/BM25 ranking repair.** Disclosed at **0.0.16** and scheduled for **0.0.17**; absent
  from 0.0.17, 0.0.18 and 0.0.19 alike.
  **The rank-preserving repair is re-scheduled to 0.0.20.**
  Why: 0.0.19's scope was replaced wholesale on 2026-08-19 by the release-tooling and
  gate-visibility work above, and the correct repair is rank-preserving normalization rather than a
  constant to tune — it is a ranking stage, not a patch. The measurement is unchanged and restated
  under *Known limitations*.
- **The sub-10-minute PR gate.** Promised for **0.0.18**, re-homed there to **0.0.19**, and not
  built in it: **the sub-10-minute PR gate is re-scheduled to 0.0.20**. Why: the target was
  unmeetable as written — one step, the unit suite, is 91% of the binding leg, so only cutting
  inside the suite can move the number, and this release added tests rather than removing them.
  Contributor-facing; it does not affect the published package.

⛔ **The PostgreSQL floor is deliberately not in this section.** It was published against
**2026-11-12**, a date that is PostgreSQL 14's upstream end-of-life and therefore not ours to move,
and it shipped in this release. A slot is ours; a deadline is not.

### Known limitations

- **The SQLite FTS5/BM25 lexical tier still ranks *worse* than the keyword floor it replaced — the
  fourth release running.** **0.0.16** disclosed it and scheduled the repair for **0.0.17**;
  0.0.17, 0.0.18 and 0.0.19 each shipped none, so the measurement and the defect both stand.
  `normalize_lexical_scores` scales each engine's scores against the best score *in its own result
  set*, flattening exactly the gap that would have ranked a mid-pack answer. On the **100,000**-item
  benchmark, against the Jaccard keyword floor on the same probes and the same code — only the
  corpus size differs — the FTS tier measures **−5.6pp recall (0.5000 → 0.4444)** and **−10.8pp
  MRR@10 (0.8334 → 0.7258)**. At **5,000** items the same comparison loses no recall at all and
  only **−3.3pp** MRR, so a small corpus hides more than half of it. See *Re-scheduled*. If you run
  a large store and your lexical results look mis-ordered, this is why.
- **The PostgreSQL floor is ENFORCED, and one dimension of its evidence is manual.** The WARN and
  REFUSE arms, the date arithmetic and the version detection are covered by the automated suite and
  by fifteen mutants. What CI cannot do is run them against a server: **the hosted runners have no
  PostgreSQL**, so the live legs were executed by hand against **PostgreSQL 16.14**, and a
  genuinely below-floor server — a real PostgreSQL 14 — was never used. The below-floor arm is
  therefore proven against a simulated version report and not against the database it describes.
  ⛔ Nothing here should be read as "enforced and verified".
- **The Windows notification sound is CALLED, not verified.** CI grades that
  `winsound.MessageBeep` is invoked with the right flag on Windows. No human has heard the result,
  and no headless runner can. The visual toast on Windows does not exist at all. Treat the arm as
  wired and unproven.
- **On Linux, the notification's *sound* needs a sound stack — and if there is none, and no
  terminal to ring, you get the banner and no audio.** mokata tries `canberra-gtk-play`
  (`libcanberra-gtk3-bin`), then `paplay` (`pulseaudio-utils`); on a terminal it falls back to the
  bell, which needs nothing. The uncovered case is an **MCP gated write on a box with no audio
  player**: an MCP server has no TTY, so there is no bell to fall back to. mokata raises the
  banner, names the degrade once, and tells you which package to install — it does not pretend to
  have made a sound. `settings.ux.notify_audio false` stops it asking. macOS is unaffected.
- **The PR gate still takes 26–31 minutes against a target of under 10, and this release did not
  measure it again.** The figures stand from the 0.0.18 cut: **1556 s**, **1791 s** and **1872 s**
  wall clock over three mirror runs, with a single step — the unit suite — at **91%** of the
  binding leg. This release added tests, so the number has not fallen. Contributor-facing only.
  See *Re-scheduled*.
- **#28 closes on "you can tell", not on "the gate blocks".** An unregistered run is still allowed
  through the phase gate. What this release fixes is that the allow no longer reads as an approval:
  you are told, once per session, that the gate is not enforcing. If you need it to refuse, wire the
  hook — `mokata init --yes` now does that for you, and `mokata doctor` reports the state.

## [0.0.18] — 2026-08-17

> 🔴 **READ THIS FIRST IF YOU USE THE MCP SERVER — 0.0.17 AND EVERY INSTALL SINCE 2026-07-28 SHIPS
> AN MCP SERVER THAT CANNOT START, AND UPGRADING IS NOT THE WHOLE FIX.**
>
> `pyproject.toml` declared `mcp>=1.2` with **no upper bound**. `mcp` **2.0.0** was published on
> **2026-07-28** and removed `mcp.server.fastmcp` — the module `mokata`'s MCP server is built on.
> From that date every `pip install mokata` resolved the SDK to 2.0.0, so **`mokata-mcp` fails to
> start and all 61 tools are absent** from Claude Code. The mokata **CLI is unaffected**; only the
> MCP server is.
>
> **v0.0.17 was published 2026-08-08 — eleven days into that window** — and it is still the latest
> published release, so a fresh `pip install mokata` today still lands broken. The defect was found
> and fixed in this release's work on **2026-08-12**, fifteen days after the window opened. It ran
> undetected because every MCP test is gated behind `skipUnless(<the SDK imports>)`, so **a server
> that could not start read as `OK (skipped=…)` and CI was green for the whole fifteen days.**
>
> **If your MCP server is broken right now, run this — it does not require upgrading mokata:**
>
> ```
> pip install 'mcp<2'      # resolves to mcp 1.29.0, the last release with mcp.server.fastmcp
> ```
>
> then start `mokata-mcp` again. ⚠ **On 0.0.17, `pip install -U mokata` alone does nothing** —
> 0.0.17's own unbounded `mcp>=1.2` re-resolves to 2.0.0 and reproduces the failure. Once 0.0.18 is
> published, upgrading *will* pull the SDK back below 2 for you, because 0.0.18 pins it; the direct
> pin above is the fix that works whichever mokata you are on. A pin change reaches nobody who has
> already installed — that is why this notice, and not the pin, is the remedy.

**The removal release.** 0.0.18 takes things away: five deprecated channels, an entire optional
graph database, and the ambiguity in what "the PostgreSQL floor" meant. What it adds is small and
about one thing — telling you when it is your move. **Three of this release's eight exit criteria
are not fully met and they are named below rather than quietly dropped.**

### Fixed

- **The MCP SDK is bounded — `mcp>=1.2,<2` — and a dead server can no longer read as green.**
  Beyond the pin (which is also applied to the no-op `[mcp]` extra and to the Homebrew
  `refresh-lock` path, which would otherwise have vendored 2.0.0 into the formula), the server now
  distinguishes **four states where the old code had one wrong branch for two**: the SDK *absent*
  (skip), *incompatible* (fail loudly), *broken — installed but its own dependency missing* (skip,
  naming the dependency), and *supported* (run). Each state carries **a remedy that actually
  works**: the incompatible branch says `pip install 'mcp<2'` and explicitly warns that
  `pip install -U mokata` re-resolves to the same SDK, which is what the shipped message used to
  tell you to do. `SDK_MIN_VERSION` / `SDK_MAJOR_CEILING` in `mcp/server.py` are asserted equal to
  the `pyproject.toml` spec, and a `MOKATA_REQUIRE_MCP_SDK=1` CI leg is the positive control that
  turns "the MCP tests skipped" from a green into a failure. **Supporting `mcp` 2.x is a port, not
  a version bump, and is filed separately.**
- **A settings-sourced command no longer reaches a shell unreviewed (`F10`).**
  `hook_cli.py`'s statusline wrapper calls `subprocess.run(command, shell=True)` on a command read
  from `settings.json`, carrying a `# nosec B602` comment that justified it as *"the user's own
  pre-existing command."* **That justification was false from `9684b62` (0.0.5) and stayed false,
  byte-unchanged, for four releases** — the setup scope defaults to `project`, so the origin is
  `<root>/.claude/settings.json`, a checkout file that can arrive by clone, pull or merged PR
  rather than by anything you typed. `shell=True` is kept — it is the feature, and mokata adds no
  execution path the harness does not already have — but the wrap command's **origin is now stamped
  and carried** with the value, `_statusline_command` **refuses a foreign origin**, and the command
  is **surfaced at setup approval** so no settings-sourced string reaches a shell without a human
  having seen it. Three approval gates were wired, not one: `run_wizard` and `run_reconfigure` had
  both been swallowing the setup plan that was supposed to show it to you.
- **A release can no longer publish a short asset set and call it a success.**
  **v0.0.17's GitHub Release carries three `.sigstore.json` bundles and no `.sig` and no `.pem`** —
  they were never created, not lost in transit. `cosign` v3.0.6 defaults to `--new-bundle-format`,
  under which `--output-signature` and `--output-certificate` are **accepted, warned about on
  stderr, and ignored**; the bundle already carries both. Two independent checks were disarmed and
  both are fixed: the build job's own `ls -l dist/*.sig dist/*.pem` **exited 0 because
  `shopt -s nullglob` was set three lines above it** (an unmatched glob expands to nothing and `ls`
  is handed no arguments), and the release action's `fail_on_unmatched_files` defaults to **false**,
  so it merely `console.warn`ed `🤔 Pattern 'dist/*.sig' does not match any files` and published the
  short list anyway. The Release's asset set is now **declared once** in
  `scripts/check-release-assets.sh` and asserted **three times on exact paths** — never a glob
  handed to an existence check — so a missing signature fails the cut instead of shipping.
  `nullglob` is kept (the signing loop needs it) and now sits next to the loop that needs it.
- **`mokata branch-protection-check` no longer reports "I could not read it" as "it is not
  protected" — and its exit contract goes from two codes to four.** GitHub returned `503` on both
  `/branches/main/protection` (REST) and `branchProtectionRules` (GraphQL) for over an hour while
  every other endpoint answered `200` and the rate limit sat untouched. The check called that
  **NOT PROTECTED** and printed its apply-protection remedy — a destructive
  `gh api -X PUT …/branches/main/protection` that overwrites whatever protection exists with a
  template. Under time pressure at a cut that is the paste that turns a transient read failure into
  real data loss. **A read fault may never suggest a write**, and no message this check produces on
  an unreadable read now contains a `PUT`. The states are named and separated — `PROTECTED`,
  `NOT_PROTECTED`, `UNREADABLE` — and the unreadable one must **earn** its pass from reads that
  actually succeeded: `repos/<repo>/branches/<branch>` reporting `protected: true` **and** a
  `repos/<repo>/rulesets` read that parses and shows every ruleset actively enforced. A *failed*
  corroborating read refuses, because re-admitting "could not read ⇒ fine" one level down is the
  same defect wearing a hat. A corroborated unreadable is a **degraded pass, not a green**: dated,
  and loud about the four assurances it did not obtain (force-push disabled, deletion disabled,
  status checks strict, the required check contexts).
  ⚠ **This is a breaking change for anything that scripts this command.** Exit `1` used to mean
  *not protected **or** unverifiable*; it now means **not protected only** — a read that succeeded
  and showed protection absent or too weak, and the one state that still carries the
  apply-protection remedy. `0` is unchanged (protected). `2` is new: the detail is **unreadable and
  uncorroborated** — refuse, check GitHub's status, retry; never write. `3` is new: the **degraded
  pass** above, deliberately **non-zero** so a caller that has not been taught what it means reads
  it as a refusal, which is the safe way round. **A caller that special-cases exit `1` must be
  updated** — what `1` used to catch is now split across `1` and `2`, and a caller that instead
  treats every non-zero alike will refuse a cut this check passed. The release preflight handles
  all four states plus an unknown-code arm that also refuses, since an unexpected exit code proves
  nothing about protection. The codes are documented on the command's entry in
  `docs/reference/cli.md`.

### Removed

- **Five deprecated channels are gone, and every one of them tells you so in the way its own data
  deserves.** The deprecated set is now **empty**; the removed set is `obsidian`, `native-memory`,
  `memory-share`, `vault` (the session-*transport* kind) and `neo4j`. A channel that is gone still
  has a user who was told it was going and who may hold data in it, so a removal is not a deletion
  of the entry — it is a different notice. There are **three classes**, because the removed things
  are three kinds of thing:
    - **`obsidian` and `native-memory`** were memory *backends* whose data sits behind a store this
      release can no longer open. If your manifest's `memory_store` chain still names one **and
      there is data behind it**, mokata now raises `RemovedChannelError` — **nothing read, nothing
      written, nothing deleted** — and names your vault path and the one way across. Before this,
      the chain still resolved: the removed strategy read as merely absent, the router degraded past
      it, and the SQLite floor answered with an **empty store, no error and exit 0**. Memory that
      read as erased by an upgrade.
    - **`memory-share` and `vault`** are files *you own*, and this release still reads them —
      `mokata memory import` and `mokata session list` restore them directly. So the notice says
      where the file is and which command opens it, and does **not** tell you to downgrade. Telling
      you to `pip install` an older mokata for something the release in your hands already does
      would be a false refusal.
    - **`neo4j`** is neither. A code graph is *derived* data: there is nothing to bring across,
      because the canonical graph re-derives it from your code. The old records could only offer
      you a downgrade plus `mokata migrate neo4j` — a command that **never existed**, since that
      channel's migration string was empty for its entire deprecated life — or point at a file
      under `.mokata/` when the graph was never there at all. It is on your own server at
      `$NEO4J_URI`, untouched.
  ⚠ **`mokata vault push/list/search/pull` and `team join --vault` are NOT affected and did not go
  anywhere.** The removed `vault` is the session-transport kind. The design-artifact vault is a
  live, supported feature that happened to share the word and the storage directory.
- **The Neo4j code-graph backend is removed** — **153 LOC across 10 modules**, including the
  **public export surface** (`knowledge/__init__.py`), the `GRAPH_TOOLS` entry and the resolution
  branches in `knowledge/layer.py`. `Neo4jUnavailable` goes with it. mokata only ever *queried* a
  graph your team populated; your database, its contents and its server are untouched. The embedded
  AST floor (or an adopted external code-graph provider) is the supported path, and it re-derives
  the graph from your code.

### Changed

- **The PostgreSQL floor is a number, not a sentence in a comment.** It moves to **PostgreSQL ≥ 15,
  target 17** — declared once as `MIN_PG_MAJOR` / `TARGET_PG_MAJOR` and derived everywhere else,
  including the three backend-guidance strings that used to state a digit and now interpolate one.
  **The reason is a date: PostgreSQL 14 reaches upstream end-of-life on 2026-11-12**, and mokata
  was still telling users to stand up a database that dies on that day. `tests/test_pg_floor_drift.py`
  grades the whole tracked corpus against the declaration, so a floor claim cannot drift out of a
  doc again. ⚠ **This release declares the floor; it does not yet enforce it at connect time** —
  see *Known limitations*.
- **The CI floor legs go from one to three.** The declared Python 3.10 floor was tested by a single
  matrix leg (`ubuntu · 3.10 · jsonschema=present`). It now also runs on
  **`ubuntu · 3.10 · jsonschema=absent`** and **`windows · 3.10 · jsonschema=present`** — the
  combination that had been **configured in no workflow at all**. And `scripts/floor-python.sh`
  provisions that floor locally in one command, reading the version from `requires-python` on every
  invocation so no version literal exists in the file to go stale. `--dry-run` prints **both**
  provisioning routes (`uv` and `python<floor>`) with the command each would run and whether this
  machine has it, and **exits 2 — not 0 — when it has neither**: a mode that reports "I cannot do
  this" must not answer with the status that means "I did".

### Added

- **mokata tells you when it is your move.** A desktop notification (and a sound) when mokata is
  waiting on a human — a gated write, a CLI prompt, an approval that has stopped the run. Both are
  **on by default** and each has its own switch: `ux.notify` (`true`) and `ux.notify_audio`
  (`true`), plus `ux.notify_level` with three levels — `harness-silent` (only the waits nothing
  else announces), `all-waits`, and **`all-prompts`, the default and the widest**. `MOKATA_NOTIFY`
  is an environment kill-switch that needs no manifest. **It is rate-limited to one notification
  per 60 seconds**, because mokata stages gated writes in batches and twenty banners for one wait
  is not twenty times the signal — it is none, plus a user who turns the feature off. It never
  fires from a test process, never fires off-TTY, in CI or under `--yes`, and never raises.
  Every OS call is an **argv list under a hard timeout with no user content in it** — same
  discipline as any other command mokata spawns. macOS and Linux have notification and audio arms;
  **Windows has neither and says so once** rather than failing quietly. On Linux the sound has
  **two arms, not one** — `canberra-gtk-play` (which honours your sound theme) and, where that is
  absent, `paplay` with the freedesktop theme's own sample — because hanging the whole feature on
  one optional package is not the same as needing a sound stack. Where neither exists and there is
  no terminal to ring, **mokata says so once** instead of being quietly silent; see
  *Known limitations*.
- **The statusline leads with the thing that has stopped.** When mokata is waiting on you, the
  wait segment is now **first** on the line — `⏳ awaiting approval p-… (+4 more)  local · mokata` —
  instead of last, behind a strip that grows, on a line every terminal truncates from the right.
  It is now composed in `statusline_badge` (what anything reusing mokata's statusline actually
  calls) rather than by hand in the one shipped caller, and the composition is pinned.
- **A bare status badge no longer means two things.** `mokata` used to be the answer both when your
  session is bound to no run (healthy) and when the surface could not be read at all (absent). The
  healthy answer is byte-identical; the unreadable one now reads `mokata ▸ ⚠ unreadable`.

### Known limitations

- **The PostgreSQL ≥ 15 floor is declared and derivable, but nothing in mokata refuses or warns
  about an older server yet.** Point mokata at PostgreSQL 14 and it will connect and work. The
  enforcement — WARN before **2026-11-12**, REFUSE after it — is scheduled for **0.0.19**, and the
  date is PostgreSQL 14's upstream end-of-life. This is a **recorded decision, not an oversight**:
  the floor is declared, derived from one constant and drift-guarded across every tracked path,
  nothing regresses for anyone, and PG14 users remain on an upstream-supported release until that
  date — so holding this release for a window of zero exposure was judged the wrong trade. If you
  run PostgreSQL 14, plan the upgrade against **2026-11-12** rather than against mokata.
- **The PR gate takes 26–31 minutes and the target for this release was under 10.** Measured on
  three mirror runs: **1556 s**, **1791 s** and **1872 s** wall clock. The gate's duration is one
  leg's duration — `windows-latest · py3.12 · jsonschema=present` was the slowest in all three and
  the run's wall clock matched it to within 4 seconds — and inside that leg a **single step, the
  unit suite, is 91% of it** (1413 s of 1552 s; 1627 s of 1787 s; 1708 s of 1868 s). ⚠ **These are
  exact durations, not estimates and not lower bounds:** all three runs concluded `success` with
  10 of 10 jobs green, and each figure is the run's own `run_duration_ms` read from the API rather
  than a job span added up by hand. Do not read 26–31 minutes as a soft or provisional number.
  This affects contributors, not users of the released package. The target was unmeetable as written — no
  rearrangement of the other steps reaches 10 minutes — and the work is re-homed to **0.0.19**,
  where the only thing that can move the number is cutting inside the unit suite itself.
- **On Linux, the notification's *sound* needs a sound stack — and if there is none, and no
  terminal to ring, you get the banner and no audio.** mokata tries `canberra-gtk-play`
  (`libcanberra-gtk3-bin`) and then `paplay` (`pulseaudio-utils`); on a terminal it falls back to
  the bell, which needs nothing at all. The case with no cover is an **MCP gated write on a
  headless-audio box**: an MCP server has no TTY, so there is no bell to fall back to. mokata
  raises the banner, **names the degrade once** (`notify-audio`) and tells you which package to
  install — it does not pretend to have made a sound. `settings.ux.notify_audio false` stops it
  asking. macOS is unaffected (`afplay` and the system sound are always present); Windows has no
  arm at all, as above.
- **The new Windows Python 3.10 floor leg HAS now executed — for the first time anywhere — and it
  went red, along with the other six unit legs.** ✎ *Updated 2026-08-18; the previous text said the
  leg had zero runs, which was true when written and stopped being true on 2026-08-17.* Its first
  run was the mirror CI for this release (run `32053041561`), and it reded with the same twenty
  failures as both Windows py3.12 legs. **All twenty were defects in the tests, not in mokata** —
  nineteen of them were two causes with a wide blast radius (a bare `"bash"` argv, which on Windows
  resolves through System32 to the WSL launcher rather than to Git Bash; and repo-relative paths
  built with the OS separator then compared against `/`-spelled names), and the twentieth was the
  floor provisioner's own dry-run assertion. All are fixed, with guards, before this release
  publishes. The leg working on its first day is the leg doing its job — the combination was tested
  by nothing before now, which is precisely why it was added.
- **The SQLite FTS5/BM25 lexical tier still ranks *worse* than the keyword floor it replaced, for
  the third release running.** 0.0.16 disclosed it and scheduled the repair for **0.0.17**; 0.0.17
  shipped no ranking work; 0.0.18 shipped none either, so the measurement and the defect both stand
  unchanged. `normalize_lexical_scores` scales each engine's scores against the best score *in its
  own result set*, flattening exactly the gap that would have ranked a mid-pack answer. On the
  100,000-item benchmark, against the Jaccard keyword floor on the same probes and the same code —
  only the corpus size differs — the FTS tier measures **−5.6pp recall (0.5000 → 0.4444)** and
  **−10.8pp MRR@10 (0.8334 → 0.7258)**. At 5,000 items the same comparison loses no recall at all
  and only −3.3pp MRR, so a small corpus hides more than half of it. **Now scheduled for 0.0.19**,
  with the rest of the ranking work, because the correct repair is rank-preserving normalization
  rather than a constant to tune. If you run a large store and your lexical results look
  mis-ordered, this is why.

## [0.0.17] — 2026-08-08

**Trustworthy evidence.** A green check means something. This release is mostly about the
instruments that decide whether mokata's own claims are true — but four of the things those
instruments found were being felt by users every day, and those are the reason to upgrade.

### Fixed

- **`UserPromptSubmit hook timed out after 30s` is gone.** The hook that injects relevant memory
  into your prompt had **no clock on its own work**. Reading its input was bounded; everything
  after that was not — so a slow store, a slow disk or a pathological turn could hang the hook
  until the harness killed it, and you saw a timeout warning on a prompt you had already sent.
  The hook's work now runs under its own budget and, over budget, emits **nothing** rather than a
  partial injection. **The budget is 5 seconds, and that number is measured, not chosen**:
  end-to-end in a cold subprocess the whole hook is ~90–100 ms, of which ~85 ms is interpreter
  start and imports; ranked recall itself runs 0.5 / 0.5 / 1.1 ms at 0 / 50 / 500 items. The
  guess going in was that recall was spending the 30 seconds. It was not, and measuring first is
  what moved the fix. (Reported as OSS #43, on Windows 11 during `/brainstorm`.)
- **Run ids no longer drift across a session, and an unresolvable run says so instead of picking
  one.** With several runs tracked in one repo, different surfaces answered "which run is this?"
  differently — `progress` read `[2/7]` on one run while stage marks landed on a different,
  unstarted one. In one live session **five tracked runs produced three distinct ids across
  surfaces**. There is now **one** resolver, and it gives three outcomes three different
  representations: **resolved** (naming which rule answered), **ambiguous** (the candidates
  listed, and mokata refuses — a stage mark in the wrong run is a false green a later reader
  trusts), and **none**. Where it refuses, **`--run <id>`** (and `mokata resume --id <id>`) let
  you say which; the old refusal named a flag that did not exist. (Reported as OSS #44.)
- **A worktree no longer forks your memory and your audit ledger.** Running a second session in a
  `git worktree` of the same repo silently gave it **its own** memory store and **its own**
  ledger — measured before the fix, not theorised. Two causes, and the second produced the advice
  that triggered the first: root-finding tested for a `.git` **directory**, and a linked
  worktree's `.git` is a **file**, so mokata walked straight past the worktree and then offered
  *"run `mokata init`"* inside it — and accepting that offer is what created the fork. Repo-scoped
  state (manifest, ledger, memory, session registry) now resolves to the **main checkout** from
  every tree, per-tree state stays local, and a worktree mokata cannot resolve is now
  **distinguishable from "not a mokata repo"** instead of sharing its message.
- **An approval you already gave stops being asked for again.** After you ran `mokata approve`,
  the statusline still rendered `⏳ awaiting approval <id>` and `doctor` still counted the
  proposal into *"N write(s) awaiting YOUR approval"* — handing you `Fix: mokata approve <pid>`
  for a decision you had already made, on the exact surface you run when you believe you are
  stuck. The state was never missing; two call sites simply never consulted it.
- **`spec amend`'s second step is finally advertised.** Amending is a two-step flow — the amend
  raises a proposal, you approve it, **and then the amend must be re-run to redeem that
  approval**. That third step was stated in exactly one place: a refusal that only fires if you
  attempt a development write against the regressed run. Follow the amend flow itself and you
  never saw it, so the menu offered one way forward that does not land the change and one way
  back that throws it away. The finish command is now named where you are.
- **Code navigation stops answering with a vendored copy of someone else's source.** A nested
  checkout inside your repo — a vendored dependency, a submodule, a worktree at an ordinary path —
  **was indexed as your source**, so *"where is this defined"* could answer with a file you do not
  maintain, **first**. Nested checkouts are now detected structurally (a directory carrying a
  `.git` entry, in both on-disk shapes) rather than by name, across every walker. The skip is
  **declared, not silent**: `mokata index` names how many checkouts it pruned and where, so a
  dependency you vendored on purpose does not just become mysteriously unsearchable.
- **A blast-radius verdict is no longer poisoned by one leaf symbol.** A symbol with no
  dependents legitimately has an empty impact set; that empty result was read as *"the graph
  could not answer"* and degraded the verdict for the **whole** approach. A leaf's zero is an
  answer, and mokata now distinguishes it from an absent one.
- **Three user-facing Windows pages stop asserting a premise that had already been falsified.**
  The guard that exists to stop mokata re-claiming the old `cmd.exe` `PATHEXT` behaviour walked a
  hardcoded list of four **source** files, so the pages a Windows user actually reads to decide
  whether the gates work on their machine were the least guarded text in the repo — and went on
  asserting it for a full release. The guard now walks all shipped documentation, and the pages
  are corrected.
- **One publisher owns a GitHub Release.** Two independent paths created the release for a single
  tag and raced; both won at different times, which is why published releases for `v0.0.9`
  through `v0.0.16` are inconsistent — three authored by a bot, five by a human, with different
  titles and, in the losing cases, **no attached artifacts**. The release workflow, which already
  owns the signed artifacts and the SBOM, is now the only publisher, and it verifies the assets
  arrived rather than assuming they did.

### Added

- **`--run <id>` on `mokata progress`, `--id <id>` on `mokata resume`** — name the run when
  several are live and mokata refuses to guess.
- **`mokata index` reports skipped nested checkouts** — how many, and where.

### Changed

- **Destructive and data-moving paths now leave an audit record, unconditionally.**
  `--drop-source` on a memory migration writes a batch record with a running count and a
  completion flag, so a drop that dies halfway is recorded as the partial it was; and the session
  **vault** re-home now runs inside the same gate as every other durable write, so each bundle's
  bytes are secret-scanned, a refused bundle is named and skipped, and a migration that cannot
  reach a ledger **refuses loudly instead of writing unrecorded** — which was reachable from the
  shipped CLI, not hypothetical.
- **The ship-readiness gate is now advisory rather than enforcing**, and says so along with what
  its promotion would require. It was counted among the enforced gates while a production path
  that reaches it could not be demonstrated; claiming enforcement mokata does not perform is the
  failure this release is named for.

### Instruments

- **One line, because you do not consume this — it is why the eight fixes above are true.** Most
  of this release went into the machinery that grades mokata's own evidence: pinning that a
  production path actually reaches each gate (rather than only that the gate behaves when
  called), a register that makes delegated writes visible to the write detector, mutation-testing
  discipline that stops a size-preserving mutant from inflating a score, an audit of all 23
  guards against whether they can grade anything, a per-check OpenSSF Scorecard differ that fails
  on any single check dropping even when the aggregate rises, and a sweep that pins every CI
  workflow instead of one. **No behaviour of yours changes because of any of it.**

### Known limitations

- **The SQLite FTS5/BM25 lexical tier still ranks *worse* than the keyword floor it replaced, and
  the fix promised for this release did not land.** 0.0.16 disclosed this and said the repair was
  **scheduled for 0.0.17**; 0.0.17 shipped no ranking work at all, so the measurement stands
  unchanged and so does the defect. `normalize_lexical_scores` scales each engine's scores against
  the best score *in its own result set*, flattening exactly the gap that would have ranked a
  mid-pack answer. On the 100,000-item benchmark, against the Jaccard keyword floor on the same
  probes and the same code — only the corpus size differs — the FTS tier measures **−5.6pp recall
  (0.5000 → 0.4444)** and **−10.8pp MRR@10 (0.8334 → 0.7258)**. At 5,000 items the same comparison
  loses no recall at all and only −3.3pp MRR, so a small corpus hides more than half of it. **Now
  scheduled for 0.0.19**, with the rest of the ranking work, because the correct repair is
  rank-preserving normalization rather than a constant to tune. If you run a large store and your
  lexical results look mis-ordered, this is why — and this is the second release in a row it has
  been true.

## [0.0.16] — 2026-08-02

**Memory intelligence at scale.** Memory that ages, summarizes itself, heals across writers and
carries typed edges — proven at 100,000 items on live Postgres rather than asserted — plus an
upgrade path that finishes the job and gates that hold on Windows.

### Added

- **`mokata upgrade` finishes the job.** Installing the package was never the whole upgrade:
  `pip install -U mokata` replaces the code and leaves `.claude/settings.json` carrying the
  wiring the *previous* version wrote, so a hook added (or a matcher widened) since your last
  `mokata setup claude` was silently absent — no error, no warning, just a gate that never
  fires. `mokata upgrade` now refreshes the harness wiring through `setup`'s own **preview-diff
  gate** and then runs the wiring check, so the whole story is one command. Human-gated end to
  end: decline either gate and nothing is written (`--no-refresh` opts out; `--yes` approves
  both non-interactively, still previewed). Hand-upgraders get the matching steps from
  `mokata upgrade`'s printed recipe, and the source-checkout route carries the same tail.
- **Stale wiring is now visible where you already are.** One verdict — "is the wiring on disk
  the wiring this mokata writes?" — surfaced on three channels, because which one can reach you
  depends on what is broken: a **SessionStart briefing line** (when the hooks still run), the
  **`status` MCP tool** (when they do not — the hooks-dead-but-MCP-alive case), and the named
  `hooks-wiring-stale` **doctor finding** both derive from. A current install sees nothing on
  any of them.
- **`mokata doctor --wiring`** — the wiring-only check: are mokata's gates wired, launchable,
  and current? Exits non-zero if not, and works on an uninitialized repo, so it is runnable the
  moment a `pip install` finishes.
- **`mokata release-notes-check`** — release plumbing, listed here because it ships. It fails
  when `RELEASE_NOTES.md` announces a different version than the tag being cut, or drops a fact
  this file declares under `### Known limitations` for that version — the measurements, the code
  identifiers and the versions, matched rather than the wording, so the notes can be written
  freely but a disclosure cannot be quietly watered down. It runs fail-closed in the release
  script and again at tag time in CI. It exists because the known limitation below was, until
  now, protected by nothing but someone remembering to re-type it.

### Added — memory

- **Memory summaries are written, not templated.** Consolidating a ≥3-turn cluster used to
  produce an f-string; it now produces a real drafted summary. The drafting is *inverted* —
  mokata hands the turn cluster to the harness agent you are already talking to, and the text
  comes back through a seam. No model is embedded in mokata and no API key is involved. The
  draft is a **proposal**: it rides the same secret-scan → human-gate → ledger path the
  placeholder did, so nothing reaches your store unapproved. With no drafter present the output
  is byte-identical to before, and a drafter that raises, times out, declines or returns junk
  falls back to the same placeholder — a *malfunction* says so loudly, because a placeholder
  shown at an approval prompt looks exactly like a real summary and you would approve it
  believing your turns had been read.
- **Memory ages.** Items now carry usage signals (`hit_count`, `last_recalled_at`) and
  bi-temporal validity windows, and recall ranking gains recency and usage terms that break ties
  between things that already match. Over-budget scopes get **proposed** archival sweeps — one
  reviewable decision per bucket. Archiving closes a validity window and never deletes a row:
  your memory is re-openable, and provenance survives. An item with no hits scores exactly as it
  did before, so existing stores rank identically.
- **Scoped memory filters in the database.** Team stores now populate and filter on scope
  columns directly rather than reading a superset and filtering in Python. If a store predates
  the backfill, mokata detects that and falls back to the slower correct path rather than
  trusting half-populated columns.
- **Two teammates writing the same memory produce a proposal, not a lost fact.** When a
  flush-time conflict is detected it becomes a healing proposal resolved through the gate you
  already use. Entries sharing an approval apply in a single transaction, so a conflict rolls
  the whole group back — a partial heal can no longer retire a fact and lose its replacement.
  Retiring a fact whose replacement is still undecided, discarded or blocked is refused outright.
  Contradiction and staleness surfacing, canonicalized subjects and conservative near-duplicate
  detection ride the same path.

### Added — worktrees and navigation

- **Pipelines can run in their own worktree.** At run start mokata now *offers* a run-bound
  worktree and branch — always offered, never automatic — keeps the run↔worktree binding
  visible, and hands you a merge-ready branch at ship.
- **`mokata worktree list`** (and a `worktree_list` MCP tool) — a read-only join of your
  worktrees against their sessions, with a staleness verdict per row (merged · no-session ·
  idle · active) and a real empty state.
- **Code navigation goes through the graph.** Navigation and impact queries route through the
  code-review graph rather than ad-hoc search, and degrade cleanly to the old path when no graph
  is available.

### Added — spec and review

- **`spec_show`** — an MCP read tool that fetches the current spec, so phase prompts stop
  re-searching the repo for something mokata already knows.
- **Re-emitting a spec no longer clobbers the old one.** A second `spec_emit` on a run archives
  and versions the prior spec instead of overwriting it, and work already in flight re-routes to
  `spec_amend`.
- **Standalone `spec` is named as supported on both surfaces.** Running `spec` without a prior
  brainstorm is an intentional path; it now says so from one shared constant rather than
  degrading silently and leaving you guessing whether you had skipped a step.
- **⚠ NEW FAILURE MODE — `mokata spec emit` and the `spec_emit` MCP tool can now refuse on a
  stale code anchor** (`code-anchor-ref`). If the design decisions your approach was approved
  against name code (`about_code`), and that code has changed since those decisions were
  recorded, emitting is blocked with the anchors named and the road out: re-read the changed
  code, decide whether the decisions still hold, then re-approve and emit. **This is a
  deliberate contract change** — both surfaces gained a way to fail that they did not have
  before, which is why it is called out here rather than only in the internal build log.
  Nothing is written when it fires. It is conservative by design: with no recorded baseline for
  an anchor, or a symbol anchor and no adopted code graph, mokata has no evidence the code moved
  and says nothing rather than blocking you on a guess.

### Changed — memory ranking

- **Memory ranking changed: a signal that matches nothing can no longer outrank one that does.**
  This alters the ORDER `recall` returns results in — deliberately, and only where an embedder is
  wired or an item carries recall history. Retrieval now holds one rule end to end: *no
  non-matching signal, alone or in combination, may outrank a real match.* Two places broke it.
  The **semantic tier** was weighted four times the lexical floor with no bound at all, and
  embedding cosine between two *unrelated* items is a positive number — so on the built-in
  token-hash embedder an item matching nothing collected more than a perfect keyword match, and
  buried the answers under filler. The tier's weight is now derived from the embedder's own
  measured noise rather than being one fixed number for every embedder: a quiet embedder keeps its
  full weight, a noisy one is held to what it can be trusted with, and an embedder that cannot be
  characterized fails closed and says so. Separately, the two **recall-history terms** (recency and
  usage) were each individually below the lexical floor but *summed to exactly it*, so an item you
  had recalled often enough tied a perfect match and won the tiebreak — they are now bounded as a
  sum, keeping their relative weighting. Measured on the 5,000-item benchmark: retrieval with the
  graph-expansion tier on went from **+0.0pp to +33.3pp recall** against the keyword floor, and the
  semantic tier stopped costing recall and ranking quality. **If you have not opted into an
  embedder (the default) and your store has no recall history yet, your ranking is unchanged** —
  arithmetically, term for term.
- **A semantic (pgvector) store no longer switches on token-hash embeddings you did not ask for.**
  Selecting the opt-in `pgvector` memory store used to resolve its embedder to `auto`, whose
  documented floor is the built-in token-hash embedder — so a team that opted into a semantic
  store *without* naming an embedder, and without the `embeddings` extra installed, silently
  filled a real vector index with token-hash vectors. Measured at 100,000 items, that tier is
  **net-negative on recall** (see the known limitation below), so it must not be switched on by
  the *absence* of configuration. Now: name an embedder and you get it (including
  `memory.embedder: hashing`, if that is what you want, and an explicit ask that falls back still
  says so); name none and the semantic tier stays **off**, with a notice saying why and how to
  turn it on. Nothing changes for a store that already names its embedder.

### Known limitations

- **The SQLite FTS5/BM25 lexical tier ranks *worse* than the keyword floor it replaced, and at
  scale it costs recall — measured, not suspected.** `normalize_lexical_scores` scales each
  engine's scores against the best score *in its own result set*, which flattens exactly the gap
  that would have ranked a mid-pack answer. On the 100,000-item benchmark, against the Jaccard
  keyword floor on the same probes and the same code — only the corpus size differs — the FTS
  tier measures **−5.6pp recall (0.5000 → 0.4444)** and **−10.8pp MRR@10 (0.8334 → 0.7258)**.
  At 5,000 items the same comparison loses no recall at all and only −3.3pp MRR, so the small
  corpus hides more than half of it: normalizing against the result set's own max only begins
  dropping real answers once there are enough genuine competitors. **This is shipping as-is and
  the fix is scheduled for 0.0.17** alongside the BM25/H-4 ranking work, because the correct
  repair is rank-preserving normalization rather than a constant to tune, and it wants measuring
  in one pass with the rest of the ranking. It is recorded here rather than left to be discovered:
  if you run a large store and your lexical results look mis-ordered, this is why.

### Performance

- **Recall no longer reads your whole memory store to answer one question.** Retrieval used to
  begin by materializing *every* active visible item and decoding each one, on every recall —
  then ranking what it had already paid for. On a 100,000-item store that was **51,606 rows and
  4,533 ms**. Each tier now nominates its own ranked shortlist in the database, the capped union
  is hydrated, and — the part with teeth — **your scope predicate travels with that query** instead
  of being applied afterwards. Same store, after: **26 rows and 20.1 ms** (225× on latency, ~2,000×
  on rows), and the read no longer grows with the store. This also fixes a real correctness bug on
  the way: the ranked query's limit used to be taken over the *whole* store and only then
  intersected with what you were allowed to see, so a reader whose matching items all ranked below
  the cut got **nothing back while their own rows sat unread underneath**.
- **Per-turn memory injection cost three-quarters of a second per prompt.** The per-turn recall
  that rides `UserPromptSubmit` was still doing the whole-store read described above — one layer
  up, where the retrieval fix had not reached it. Measured on a 100,000-item store over 20
  consecutive turns: **787.0 ms → 36.8 ms per turn (21×)**. If you use mokata on a large store,
  this was a latency you paid on *every single prompt*.

### Fixed

- **Windows is now actually first-class, as the docs already claimed.** `platform-support.md` has
  described mokata as "a first-class citizen on Windows, macOS, and Linux" — and for the
  self-protect gate that was **not true**: it enforced *neither way* on Windows. The tokenizer
  treated `\` as a shell escape (it is POSIX's escape character, but Windows' path **separator**),
  which collapsed `C:\…\site-packages\pkg\mod.py` into a string with no path components left — so
  a write into an installed mokata **was never judged at all** (exit 0 where a block is required),
  while ordinary in-repo writes were **over-blocked** because their paths collapsed to relative
  ones that resolved outside the workspace. Both directions came from one root cause and are fixed
  at the root; POSIX tokenization is byte-identical. Alongside it: a POSIX-only `os.geteuid` call
  evaluated at *import* time took an entire test module down during discovery on Windows, and hook
  output capture and worktree path comparison are now encoding- and separator-agnostic. **This
  release makes the platform claim true rather than editing it down** — the Windows CI matrix now
  *executes* these paths instead of asserting about them as strings.
- **Re-entering a pipeline no longer wedges the approval loop.** Returning to brainstorm on an
  existing pipeline and re-generating the spec used to pop an approval prompt on every request;
  approvals are now keyed to the pipeline, and the shared awaiting-head names the other pending
  writes rather than leaving one invisible.
- **A re-entered session can see its own pipeline's state.** MCP state is scoped to the resolved
  evidence run instead of the current session id, so refusal gates stop going quiet across a
  `/clear`.
- **Review verdicts survive a new session.** Verdict lookup is session-aware and keyed to the
  bound run, a run-less read fails closed rather than guessing, and the backward verdict scan is
  bounded without the answer ever depending on the bound.
- **A failed review record is loud.** Recording a review verdict now exits non-zero and says so
  on failure, and both surfaces distinguish "could not read the verdict" from "there is no
  verdict" — previously the same silence.
- **One source of review truth.** The orphaned `check_ship_readiness` path is gone (it carried a
  trust-the-caller shape and a `criteriona` render bug); review status and recording are twinned
  across CLI and MCP.
- **The Homebrew formula vendors 29 resources, not 28** — the 0.0.15 note above miscounted
  against its own lockfile.

### Security

- **Hooks resolve without a shell that completes filenames for you.** Plugin hooks previously
  leaned on cmd.exe's `PATHEXT` completion of an extension-less path — which is a *shell*
  behaviour, not a process-spawn one. Where the harness does not use that shell (PowerShell is
  the default on Windows CI), the launcher did not resolve and **`secret-guard` and `gate-guard`
  simply did not run** — the scan and every run-state gate silently off, with no error to see.
  The setup route now uses the exec form, the plugin route names its shell explicitly, `doctor`
  reports a per-shell finding, and the CI matrix *executes* hooks across platforms rather than
  asserting about them as strings. A self-resolving shim plus a hard `doctor` check cover the
  matching GUI-minimal `PATH` case, and an unresolvable wired hook is now a loud failure instead
  of a quiet one.
- **Writes to mokata's own installed code are blocked, non-overridably.** A single verdict covers
  writing into site-packages, into a mokata install, or outside the workspace root — including
  the Bash side-door. There is no override flag and no environment switch.
- **The secret scanner stops flagging your variable names.** The entropy backstop scans assigned
  *values*, not identifiers, and an anchored word-structure exemption keeps `SCREAMING_SNAKE` and
  `camelCase` names from reading as high-entropy tokens — under a known-shape floor, so a real
  AWS key in a well-named constant still blocks.
- **`mokata secret ignore`** — when the entropy layer is still wrong, you can record an ignore,
  but only through the CLI, only for the entropy layer, keyed by content hash, and version
  controlled. Signature-detected credentials are **refused by name** and can never be ignored.
  Entries expire on content, not on a timer: rename the identifier or delete the line and the
  entry reports inert. A forged ignore store with a valid checksum suppresses nothing, because
  signature findings never reach it.

### Documentation

- **[`mokata-hook: command not found`](https://mokata.ai/how-to/fix-mokata-hook-command-not-found/)**
  — a troubleshooting page titled by the literal error string, so searching the error finds the
  fix. Claude Code drops an unresolvable hook silently, which makes a dead seatbelt and a
  working one look identical from the outside; this page names that and fixes it.
- **[Which setup command do I need?](https://mokata.ai/how-to/which-setup-command/)** — a
  decision table for `mokata init` (your repo) vs `mokata setup claude` (your agent) vs the
  plugin, plus the upgrade runbook.

## [0.0.15] — 2026-07-22

**Simplification & retrieval foundation.** One storage shape, real retrieval tiers, consented
embeddings, a robust MCP surface, and graduated adoption. No breaking changes; no schema-version
bump; local stays the zero-config default. Requires **Python ≥ 3.10**.

### Added

- **Real lexical retrieval.** Memory recall's lexical tier now ranks **in the database** —
  SQLite **FTS5 + bm25** locally, Postgres **tsvector + ts_rank** for teams — replacing the
  Python keyword-overlap scan. The index stays in sync via DB triggers (any writer, any client),
  a build without FTS5 degrades cleanly back to the keyword floor **and says so**, and
  `lexical_mode` reports which engine is actually ranking.
- **Consented semantic tier.** A real embedder ships as the `mokata[embeddings]` extra
  (model2vec, numpy-only) — **installed only on explicit interactive consent** (decline is
  recorded once, never re-asked; `--yes`/CI can never reach pip). Zero-dep hashing remains the
  fallback, honestly labeled. pgvector is wired **opt-in** for teams (HNSW provisioned at
  `team init`). The index is **stamped with the embedder identity**; changing embedders refuses
  into a gated `mokata memory reembed` — mixed-embedder vectors can never silently poison
  recall. `mokata doctor` reports the live retrieval stack.
- **Team-DB onboarding that catches the classic traps.** `mokata team connect` inspects the
  connection string's shape (secret-free — the value is never echoed or stored): it names the
  provider and **flags transaction-mode poolers** (Supabase :6543, Neon `-pooler`, RDS Proxy)
  before they silently break sessions. `mokata doctor` gains a DSN **deep-check** that names the
  failing layer — driver / network / auth / pooler / schema-version — each with its fix.
- **A robust MCP surface.** Every tool call is **bounded** (60s interactive; `baseline` capped at
  120s instead of 10 minutes of silence) and returns a structured status from one documented
  vocabulary — `timed_out` names the operation and the CLI fallback; exceptions return in
  mokata's own voice; no call can return nothing. Tools carry **typed annotations**
  (read-only/destructive/idempotent/open-world), a `response_format` (concise default), **cursor
  pagination** (`audit` no longer returns the whole ledger by default), and typed **input
  validation** with a path-traversal guard. A gated write's result now **leads with
  `AWAITING APPROVAL`** — proposal id + the exact approve/abort commands — `mokata doctor` shows
  what's pending, the statusline shows `⏳ awaiting approval`, and every gated tool documents the
  three outcomes (waiting / human-declined / fault) so waiting is never mistaken for stuck.
- **Graduated adoption.** `mokata init --mode seatbelt|memory|full` — three named on-ramps, each
  printing a quickstart whose commands were verified against that mode's real wiring. `memory`
  and `full` offer the embeddings extra through the consent flow; `seatbelt` never does.
- **One-time gated migrations.** `mokata migrate <channel>` moves obsidian / native-memory /
  vault / memory-share data into the canonical store — preview → explicit approval → WriteGate
  with provenance, idempotent, never destructive of the source.
- **Backup, done properly.** `mokata memory export` / `import` is now the single backup/restore
  surface: timestamped files under `.mokata/backups/`, secret-scanned both directions,
  provenance-stamped on import — and a round trip **never launders approval status**.
- **`mokata approve --list`** — see every write waiting on you (ids, tools, age; never content).
- **Prior-art gate, live.** Spec emit (MCP + CLI) now structurally refuses when the bound
  prior-art step didn't run — reading the durable approval record on both surfaces.
- **Setup legibility.** `mokata doctor` reports whether mokata's skills/commands are actually
  wired in *this* root (the empty-`/`-menu case, e.g. a fresh worktree), and a new session on an
  un-wired root explains why and names the fix.
- **Homebrew machinery.** The formula is now generated — url, sha256, and all 29 dependency
  resources rendered from a lockfile by script, verified end-to-end with a real
  `brew install` + working MCP server. The tap publish follows this release (pip/pipx remain the
  live paths until it lands).

### Changed

- Crash-safety: every committed-config writer (manifest, constitution, stack import, graph pin)
  now writes **atomically** — a mid-write crash can no longer corrupt `.mokata/manifest.json`
  (which, since this release, would loudly refuse rather than silently misbehave).
- Team-mode journal reads are **cached on file identity** and the journal **compacts** past a
  flushed-entry threshold — team repos no longer slow down forever.
- Session transports are **derived from the repo's mode** (solo = local files, team = the one
  Postgres DSN) with `--file` as the explicit escape hatch; a team repo with no DSN **refuses**
  rather than silently writing a private local file; a torn manifest fails closed with the fix
  named.
- MCP write tools resolve their configuration **once per call** (was three times).
- The graph status hint now names the **actual answering backend** — the embedded AST floor no
  longer mislabels itself as "the grep floor".
- CI actions bumped to **Node-24-native** releases across all workflows (still full-SHA-pinned);
  the release-consistency check now also **guards the published action pins**, so they can never
  drift from the release version again.
- Docs: a ground-up truth pass across every public page (107 findings fixed), a rebuilt landing
  page, and slash commands documented in the form your `/` menu actually shows (bare `/name` on
  the pip route) — enforced by a docsync guard.

### Deprecated

- The **Obsidian** and **native-memory** memory backends, the **vault** channel (transport +
  artifact vault), the **memory-share.json** channel, and the **Neo4j code-graph backend** — each
  warns once per repo, keeps working, and has a gated migration (`mokata migrate <channel>`).
  **Removal is scheduled for 0.0.17.** Committed manifests listing deprecated providers still
  resolve (with the warning) — nothing silently vanishes.

### Fixed

- **Spec-amend no longer reads as stuck.** The amend flow returned instantly but buried the
  proposal id under the payload; it now leads with the awaiting head — and a bug where
  `approve=true` silently swallowed the demotion warning is fixed.
- **The MCP server was dead on arrival on Python 3.12** (a missing typing import at startup) —
  fixed, and a startup smoke test now stands the real server up over every tool in CI.
- `ci_check` with a malformed comma-list silently returned PASS over a change it never checked —
  malformed input is now a typed refusal.
- The team audit view reported the total count while returning a truncated page — counts are now
  consistent (page vs total, explicit).
- The bare `mokata approve` listing leaked memory *values* into a model-readable surface via item
  summaries — listings are now content-free.

### Honest boundaries

- **Scope filtering is not yet pushed into SQL** — the scope columns exist but aren't populated;
  pushing them down naïvely would have misfiled every team item as personal, so it waits for the
  0.0.16 write-path work (filed, guarded by a test that fails if anyone half-ships it).
- Some **runtime strings still print `/mokata:<name>`** command forms the pip-route `/` menu
  doesn't show (docs are fixed and guarded; the runtime sweep is filed for 0.0.16).
- The **live-Postgres CI legs** (real psycopg/tsvector/pgvector semantics) are wired as an opt-in
  workflow and were proven against a real engine locally; the hosted run awaits its first
  dispatch.
- `brew install mokata` is **not live until the post-release tap push** — pip/pipx are the
  canonical paths today, exactly as the docs state.

## [0.0.14] — 2026-07-17

**Graph mandatory + trust fixes.** The codebase graph becomes a first-class, always-on structural
layer with an honest fallback, and several trust surfaces are tightened. No breaking changes;
additive; no schema change; local stays the zero-config default. Requires **Python ≥ 3.10**.

### Added

- **Embedded stdlib-AST floor.** A zero-dependency structural backend now ships in the box: on a
  Python repo it answers callers/callees/imports/blast-radius by name-resolution
  (`degraded=false`) — a real floor **above** grep, not the adopted graph. Adopt a richer graph
  with `mokata graph adopt [code-review-graph|serena]` (human-gated); `mokata graph status` reports
  which backend actually answers today.
- **Graph mandatory-by-default.** `settings.graph.required` defaults **true**: a *degraded*
  (grep-floor) blast radius is **refused** as a decision input rather than letting a lexical guess
  drive a decision. The escape is explicit and honest — `--allow-degraded` accepts the degraded
  evidence for the session, is **TTY-reconfirmed** (a model cannot type it) and **ledgered**, and
  the result stays marked degraded.
- **Freshness-before-answer.** Every graph query front-runs a freshness check; a known-stale graph
  rebuilds *before* it answers, and a rebuild failure degrades loudly to the AST floor on **current**
  files — never stale structure.
- **The 9th backed gate — `approach-approval`.** The idea→code jump is now physically blocked: with
  a run registered but no approach approved, a native `Write`/`Edit` to an implementation file is
  refused (exit 2) by the gate-guard hook. It is the 4th run-state gate, overridable like the others
  (named, reasoned, session-scoped, ledgered).
- **Opt-in in-chat approve.** An `mcp__mokata__approve` tool can be enabled
  (`settings.approvals.in_chat`, **default-OFF**; enabling is itself a human-gated, ledgered config
  write). It performs the same single-use, content-hash-bound, expiring approval as `mokata approve`,
  never rides the `mcp__mokata__*` auto-grant (setup writes a `permissions.ask` entry so the harness
  prompts on **every** call), and is ledgered `actor="chat-relayed"`. Out of the box the model still
  cannot mint its own consent.
- **Typed approach `decisions[]`.** An approved approach carries machine-readable decisions
  (statement · rationale · `about_code` anchors · deferred); at spec emit the deferred scope
  **derives** from `decisions[].deferred` (one truth, never hand-written twice), and review's first
  pass compares the diff's actual reach against the declared anchors (undeclared reach is a
  divergence finding). A **prior-art bound step** now gates brainstorm: approach approval is refused
  unless the prior-art step actually ran.
- **Setup one-shots ledgered + reset tombstone.** The six former setup one-shot writers sit in a
  **ledgered** register (TTY consent + audit record), the `KNOWN_BYPASS` register is **empty** and a
  sweep fails if any ungated durable writer ever appears, and `mokata reset` writes a user-scoped
  tombstone that survives `.mokata`'s removal.

### Changed

- **Session-true statusline + run lifecycle.** The active-run badge resolves **session-aware** (a
  fresh session never wears another session's run); a **shipped** run retires from the active badge
  and from `mokata progress` while a spec-emitted-but-unshipped run stays active — nothing is
  deleted, and explicit `run_id` views + resume still work.

### Fixed

- Simulated exec batches now report **zero** actual token spend and a `simulated` (never green)
  review verdict, instead of a placeholder estimate or a false pass.
- `offer_text_once` never raises; the tiered-semantic retrieval branch is kept and marked; and the
  `reset` propose→approve→redeem round trip no longer crashes — the delete is deferred past the gate
  so an approved record is never orphaned.

## [0.0.13] — 2026-07-14

**Correctness & Trust — the seatbelt is now enforced, not advertised.** Every change in this release
fixes silent data loss, a race, or a gate that could be walked around. No breaking changes; additive;
no schema change; local stays the zero-config default.

### Fixed — live bugs that were biting

- **Team writes never flushed on a custom DSN (C-1).** Teams on `team connect --dsn-env CUSTOM` read
  fine but **never flushed a single write**: health, flush and sync were hardwired to `MOKATA_PG_DSN`
  while the read backend honoured the configured env. Writes journalled forever and nobody was
  warned. There is now **one DSN resolver** — health, preflight, flush, reads, audit and session
  transport all resolve the same env var, the literal is named in exactly one module, and CI pins it.
- **The spec gate could brick every implementation write.** `emitted_spec` had **no writer reachable
  from any surface** and `spec_corpus` was read by three surfaces and written by none — so
  `spec-check` always answered "no saved specs — skipped". Because an approved approach *is*
  persisted and the gate *is* wired, the spec-persisted gate then blocked **every** implementation
  write after a real approval, permanently, pointing at a surface that did not exist. A brick, not a
  seatbelt. New `mokata spec emit` / `mokata spec show` + a gated `spec_emit` MCP tool, one committer
  behind both. Verified end-to-end: brick → emit → gate advances to TDD → RED → write allowed.
- **WAL-switch race** (found by the new two-process stress). `SQLITE_BUSY` on the delete→WAL switch
  was believed as a *permanent* degrade: a false user-facing notice, and the losing process stayed on
  the rollback journal. Now transient-retry + sibling-win; a non-busy refusal still degrades.
- **Approval misattribution.** The approval id was a *predicted* ledger sequence and could name the
  wrong entry under a two-process race. The gate now holds the ledger lock across commit +
  approved-record, so an approval carries the **real** assigned sequence (the human gate stays
  outside the hold).
- **Access control failed open.** Team-mode's identity/access fallback silently fell open. It is now
  **deny-by-default**; the one residual half-install path is named, loud, and stays local rather than
  posing as governed.
- **Fabricated ledger rows.** The sequential task floor invented `output="processed:<id>"` and
  `ok=true` for work **nothing ever ran** — and since the ledger is hash-chained, the fabrication was
  durably *attested*. The floor now runs the caller's real runner (real `ok`, failures included); with
  no runner nothing executes, so the result and its ledger row carry `simulated: true`, and every
  consumer (lanes, dashboard, why-timeline, progress counters) **labels it and never counts it**.
- **Silent degrades, swept.** 30 fixed. The worst: a torn or tampered ledger line made the hash-chain
  tamper check report **INTACT**; a scope-*widening* spec amendment silently skipped the blast-radius
  gate and was approved as if the lens had run; and the secret-guard hook swallowed its own
  `ImportError`, so every Write/Edit/Bash proceeded **unscanned for secrets**, silently, forever. All
  three are now loud and fail closed. `doctor` can answer "what degraded this session?", and a
  registered sweep keeps unclassified broad handlers out of CI.

### Added — the seatbelt

- **Hook-enforced gates.** A `PreToolUse` hook enforces run-state gates on **native Write/Edit**
  (exit 2) — not only on mokata's own tools, which was the hole. Two gates fire per run: no code
  before a persisted spec, and no code without a failing test (**RED is the permission to
  implement**). Test files are always writable. Corrupt state fails *open* on the gate; ambiguity
  between windows can never block. The P14 override (`mokata gate override / status / clear`) needs a
  named gate and a reason, re-confirms on a TTY, is session-scoped and hash-chain ledgered — and has
  **no MCP surface, by design**.
- **Human-minted approval — the model can no longer type its own consent.** `approve=true` /
  `confirm=true` were model-typed booleans that stood in for a human decision. They are demoted: they
  return a proposal and an honest note, and **commit nothing**. A commit now requires an on-disk
  approval record minted by **`mokata approve <id>`** in a separate TTY — content-bound (approving X
  then committing Y is arithmetically impossible, not merely refused), single-use (verify-and-burn in
  one locked read-modify-write), session-scoped, expiring, fail-closed off a TTY, and ledgered. There
  is **no `approve` MCP tool and no slash command** — a model-invocable approve *is* the hole. The
  secret hard-block survives a real human approval.
- **The trust dial is wired.** `settings.trust` was dead code: nothing in the codebase ever
  constructed a trust policy, so `read-only` did **nothing** while `doctor` linted the levels and the
  docs described them. A single write-policy seam now carries trust + tool identity + verified consent
  from the MCP boundary into every gate that actually writes, and read-only refuses *before* proposing
  (ledgered) rather than walking a human to a terminal for nothing. **Honest ladder, printed by
  `doctor`:** on MCP it is really *read-only ▸ write-allowed* — after human-minted approval,
  propose-only and gated-write coincide, so the middle rung pins the floor but adds no teeth; CLI
  writes carry identity but the dial is not yet enforced there.
- **The zero-bypass audit.** An AST sweep forces **every durable-write site** in `src/` into
  *gated* / *ungated-by-design* / *known-bypass*; an unregistered writer **fails CI** (tripwire
  proven by planting one), stale entries fail, the register is frozen, and the disposition prints on
  every push. It closed three real side doors: memory consolidation wrote outside the gate (being
  journal-first made it *look* governed), export was gated but never **scanned** on either surface
  (the two composed — one plants a secret, the other exfiltrates it), and a direct migrate clobbered
  a teammate's row and left `revision` stale, corrupting compare-and-set for *later* writes.
- **Scope binding — born from a real incident.** An agent built batch update/delete although the
  saved spec had **deferred** it, treating a user's instruction as authorization. The spec now carries
  a machine-checkable scope (authorized globs + deferred items with paths and literal markers), and
  the hook reads the incoming **content** (which it used to discard) — so a deferred feature added to
  an *authorized* file, the incident's actual shape, is caught with exit 2. The only road back is
  **`spec amend`: a forced phase regression** — writes blocked, completeness and blast-radius re-run,
  a fresh human approval, spec v*N*+1 with v*N* superseded (not deleted), RED owed for the new
  criteria, then a resume from the last passed gate. **A user's instruction is authorization to ASK,
  not to build.** Honest boundary: paths and literal markers, never semantics.

### Added — multi-session safety

Every Claude Code window is its own process, and every in-process lock was exactly that — per
process.

- **Atomic state** (temp + fsync + replace, plus OS file locks): a torn write used to **silently
  erase** state.
- **Session identity**: a minted `session_id` and session-scoped state keys — the keys were per-repo
  singletons that clobbered each other across windows, and the run id had no generator at all — plus
  `mokata windows` to see them.
- **Worktrees**: detected, offered (human-gated), and sharing one team project identity.
- **Ledger**: hash-chained with a locked O(1) sequence, a self-healing counter, `verify()`, and a
  `doctor` finding.
- **SQLite WAL** with an explicit busy timeout, an **idempotent single-flusher** sync, and a
  read-modify-write / TOCTOU sweep (nine racy shared sites closed).
- **Two-process stress in CI** (Linux + Windows): a seeded 2×2000-operation mixed workload with 16
  named invariants and the seed + replay command carried in every failure message.

### Added — session save & share

The save path **did not exist in production**: the brainstorm-progress, gate-checkpoint and
spec-emit writers had zero non-test callers, so the whole bundle/resume stack read state that nothing
ever wrote. An interrupted brainstorm was unrecoverable, and push reported "nothing is in progress"
while one was.

- **`session save`** — ungated by design (consent binds at the **share** boundary, not the local
  save) and wired to the real pipeline moments. Survives `kill -9`: the resume is a genuine disk
  round-trip, not an in-memory reset.
- **Per-turn autosave** — a crash loses **at most one brainstorm turn**, proven numerically. Exactly
  one state write per turn, and zero network on the save path.
- **Bundle v2** — a version-aware hash that binds the transcript, metadata and cross-repo flag (forged
  flags are caught), a bounded, secret-scanned transcript, and `--save-first` / `--allow-in-progress`
  / `--requirements-only` cross-repo requirements sharing.
- **Approval never crosses machines.** A real hole: hydrating a bundle imported the approved approach
  and its approved flags **verbatim** — approval authority travelled with the file. It is now stripped
  at the single hydrate seam, on every transport: the receiver's own gate owns approval, and the
  HARD-GATE survives every round trip.

### Added — data safety (D-rows)

- **No runtime DDL** — schema is verified, never created at runtime, so a team can no longer silently
  degrade to local SQLite; and a schema-version **range** so a version bump does not hard-split a team.
- **Downgrade-safe memory docs** — read-but-never-write compatibility, unknown fields preserved, and
  every mutation path (**including prune**) refuses a doc it cannot fully read: destroying fields you
  can't read is the same bug wearing a different verb.
- **Vault integrity failures are auditable** — a pull that fails its hash check records a
  hash-chained `vault_integrity` event (by hash *prefix*, never restating the artifact) and refuses,
  copying nothing.
- **`docsync` false positives fixed at the source** — 35 of them, in three fabrication classes; the
  allow-list that was masking real drift is gone, and reach is pinned so the fix can't disarm the
  check.

### Honest boundaries

These are real, registered, and not excused:

- **"Zero writes bypass the gate" is NOT true repo-wide.** It *is* true — and proven — of the memory,
  export and migrate funnel. **Six CLI/bootstrap setup one-shots** (init, harness setup, skill
  write/prune, governance lifecycle remove) still write without passing the gate. They sit in a frozen
  six-entry register that CI enforces, and they are filed for **0.0.14**.
- **The gates bind Write/Edit and mokata's own tools.** An agent with arbitrary **shell** access is
  out of scope — Bash is a side door the hook does not gate.
- **The trust dial is not enforced on the CLI** yet, and propose-only has no extra teeth on MCP beyond
  the human-approval floor. Both are filed, not built.
- **The Windows two-process-stress proof lands on public CI.** The step is wired on both operating
  systems; the private repo's Actions are billing-constrained, so the Windows cells and the live
  database leg are verified on the public mirror's CI at the cut, before publish.

## [0.0.12] — 2026-07-08

**A legible skills pipeline, native domain knowledge, and a docs↔code reconciler. No breaking
changes; additive; local stays the zero-config default; no schema change.** This release makes
mokata's existing pipeline visible and continuous, adds ten clean-room domain-knowledge skills that
attach to the phase where they apply, and ships a new skill that keeps your docs true to your code.

- **Skills are now legible.** Every skill carries a `## Contract` (what it CAN do, what it MUST NOT,
  and which real gate backs each boundary) and an active-skill banner, single-sourced so the
  statusline, in-chat surface, and `mokata progress` always agree. Each skill also gains an
  anti-rationalization table and a verification checkbox, and skills auto-engage when the moment
  fits. `mokata skills` now lists the **complete** curated catalog — grouped into runnable pipeline
  skills and standalone/auto-firing ones (`docsync`, `govern`, `session`, `playbook`, `mcp-repair`),
  each with detail and search.
- **Ten native domain-knowledge skills.** API design, security & hardening, performance,
  frontend/accessibility, browser testing, CI/CD, git workflow, deprecation & migration,
  documentation/ADRs, and shipping & launch — each attaches to the pipeline phase where it applies
  and feeds the gate already running there (e.g. security items are hard-enforced rules; an API
  contract change walks its blast radius; a deprecation records to the ledger). Authored clean-room
  from primary sources (OWASP, RFCs, web.dev/Core Web Vitals, MDN/WCAG, Google eng-practices) with
  cited URLs.
- **`mokata docsync` — keep docs true to the code.** Point it at a doc (`mokata docsync <path>`) or
  let it find the relevant docs; it audits every claim against the code (commands, config keys, skill
  counts, install path, versions) and highlights drift with severity, then offers **human-gated**
  fixes (preview the diff, write only on approval). It also auto-fires when a change touches a
  documented symbol.
- **Develop shifts problems left.** On a non-trivial ambiguity, develop now stops, asks one question,
  and amends the spec (human-gated) before continuing — instead of assuming and surfacing the issue
  at review. Brainstorm gains a design pre-mortem and a doc-freshness check.
- **Fixes.** Hooks resolve reliably under a GUI-launched minimal PATH (SessionStart briefing +
  secret-guard no longer silently skip); team-mode memory resolves conflicting scoped items to one
  winner; a team-Postgres read-through cache keeps retrieval and gates from blocking on the network.
- **Hardening & docs.** CI dependency installs are hash-pinned (`--require-hashes`) for a stronger
  supply-chain posture, and a new developer "How it works" documentation section explains the
  pipeline, gates, knowledge graph, memory, governance, and the domain-skills layer.

## [0.0.11] — 2026-07-07

**Team mode — a shared, governed team brain over your own Postgres. No breaking changes; additive;
local stays the zero-config default.** mokata gains an explicit **run mode** and the infrastructure
to share a governed brain across a team — on the team's own database, with nothing ever phoned home.

- **Run mode, first-class and visible:** `mokata mode` shows the current mode plus a team-readiness
  preflight; `mokata mode set local|team` switches it through the human-gated write path. `local`
  is the zero-config default (a no-op that writes nothing on an already-local repo); `set team`
  runs a **fail-closed** preflight — a usable run identity, `$MOKATA_PG_DSN` present, the DB
  reachable within a ≤500ms probe, and a compatible schema version — and only then activates. Team
  mode is **never half-activated**, and the mode is surfaced in the status badge, the SessionStart
  briefing, and `mokata doctor`.
- **Team setup on your own backend:** `mokata team init` is first-time setup and the **sole owner
  of DDL** — it guides a backend pick (`--backend managed|compose|local`, managed DSN the golden
  path), fails closed with a named fix when `$MOKATA_PG_DSN` is unset, provisions the shared tables
  idempotently on **vanilla Postgres ≥14 (no extensions)**, pins the team project identity, and runs
  a live CONNECTED test. `mokata team join <source>` is the new-member onboarding path (a joiner
  never runs DDL): it chains **adopt → connect → activate → vault pull → onboard → consent → doctor**,
  each a confirmable step, inheriting the pinned team project id. The individual steps ship too —
  `status`, `adopt`, `connect --dsn-env <ENV>`, `disconnect`. The DSN **value is never stored** (only
  the env-var name), and **mokata hosts nothing**.
- **Shared memory over Postgres:** a team-shared store with a **scope hierarchy** (personal →
  project → team → global), **typed items** (rule / guardrail / best-practice / context / reference
  / decision) each carrying an **enforcement binding** (advisory / soft / hard), **in-run hard-rule
  enforcement**, and shared **formulas** (typed domain facts). `mokata memory promote` moves a rule's
  enforcement binding (human-gated); `mokata memory review` runs the proposal workflow (Draft →
  In-Review → Approved, proposer ≠ approver).
- **Journal-first team writes, conflict-safe:** every durable team write lands in a **crash-safe
  local journal first**, so **offline never blocks** and nothing is lost. `mokata sync` flushes and
  reconciles — each flushed write **inherits the ledger id of its original human approval** (never a
  governance bypass) and is re-**secret-scanned**, and each memory write is **compare-and-set** on a
  revision column so a concurrent-writer conflict **surfaces through the human gate**, never a silent
  last-writer-wins.
- **Scoped-consent access + audit-publish consent:** access to the shared brain is governed by
  **scoped consent**; `mokata audit --consent show|grant|revoke` manages a **revocable standing
  consent** for the batched audit-publish (captured during `team join`), while the per-publish
  secret-scan still hard-blocks — never a governance bypass.
- **Release safety:** `mokata branch-protection-check` verifies the public default branch is
  protected — no force-push, no deletion, required checks — **fail-closed** (exit 1 if unprotected or
  unverifiable), auth supplied by the `gh` CLI (no token hard-coded or accepted).
- **Team ops kit:** a `docker-compose.team.yml` + `.env.example` for self-hosting the shared
  Postgres, and an `llms.txt` at the docs root.

**Also:**

- The in-Claude-Code MCP repair skill is renamed to **`/mokata:mcp-repair`**.
- `mokata setup claude` surfaces an explicit **permission-grant** step when wiring the MCP server.
- **Python ≥ 3.10** is the supported floor.

## [0.0.10] — 2026-07-06

**"Inside Claude Code" — richer in-terminal UX, a gated settings wizard, a `doctor` coverage
matrix, and three hook/setup fixes. No breaking changes; additive; no new dependencies.**

- **`/mokata:menu` command palette:** `mokata menu` shows every mokata command and skill on one
  screen with gate markers, derived from the shipped command/skill files (single source — no drift).
- **`/mokata:docs [topic]`:** points to the published docs — lists topics with their URLs and
  resolves a topic to its page. Docs are read online, not bundled in the wheel; local-first (never
  fetches at runtime).
- **Gated settings wizard:** `mokata config wizard` walks you through mokata's settings
  interactively — every change routed through the same human-gated write path (secret-scan + schema
  validation + write gate + audit ledger), and fail-closed when non-interactive. It's a front-end,
  never a second write path.
- **Consistent output + `mokata doctor --matrix`:** verdicts, progress, and doctor tables now share
  one look (colour on a TTY; clean ASCII when piped or under `NO_COLOR`). `mokata doctor` gains an
  opt-in capability **coverage matrix** — pass / degraded / fail for every capability, single-sourced
  from the resolver.
- **Token-estimate calibration:** the tokenizer-free chars÷4 estimate now logs estimate-vs-actual to
  the ledger, so the ~2k briefing budget's safety margin is measured, not merely asserted.

**Fixes:**

- **Hooks never hang.** `mokata-hook statusline` / `session-start` no longer block if stdin is an
  open pipe with no writer — a bounded read falls back to defaults (the "hooks never block a
  session" contract).
- **Mis-wired hooks are visible.** `mokata-hook` with a missing or unknown subcommand now exits
  non-zero (exit 1) instead of looking successful — and never uses the reserved security-block code.
- **Clean uninstall.** `mokata unsetup claude` removes config files it created once they become
  empty instead of leaving `{}` husks; files that still hold your own content are preserved.

## [0.0.9] — 2026-07-04

Promotes `0.0.9rc1` unchanged (same code; version fields and notes only). Install with
`pip install mokata`.

**Installs from PyPI, no clone — and the MCP server works out of the box.**

- **pip-installable:** `pip install mokata` now ships everything (command templates, hooks, and
  Agent Skills are packaged in the wheel) — no repo clone needed. The bundled MCP server's SDK is a
  default dependency on **Python 3.10+**, so `mokata-mcp` runs out of the box (on 3.9 the CLI still
  works; the MCP server prints a clear upgrade message).
- **One-command wiring:** `mokata setup claude` registers the MCP server at an absolute path,
  verifies the connection (`CONNECTED ✓`), and wires commands + skills + the status line. New
  `mokata mcp start | status | install`, and a `/mokata:mcp-repair` repair skill that re-registers the
  server from inside Claude Code.
- **Skills stay fresh on update:** re-running `mokata setup claude` now syncs the Agent Skills and
  prunes stale/removed mokata skills (your own skills are never touched).

**Progress you can see, and a review you can trust.**

- **Redesigned always-on status badge:** the full brainstorm → spec → develop → review → ship arc,
  each stage marked done/current/pending, with a live `develop [done/total]` counter. Configure via
  `settings.ux.badge_verbosity` (`full` default | `minimal`). `/mokata:progress` now shows the
  user-stage arc and what's pending this session.
- **Independent review closes the pipeline:** `/mokata:review` runs as a **fresh-context subagent**
  by default (re-deriving its verdict from a self-contained brief, not the builder's context), and
  `/mokata:ship` now **blocks unless a passing review is on record** for the run — evidence over
  claims. Degrades cleanly to inline review where a harness has no subagents; toggle with
  `settings.review.independent`. Fixes review not reliably firing after `develop`.
- **Brainstorm saves a plan:** when you approve an approach, the design write-up is saved as a plan
  file; `mokata plan list | show | export` keeps an editable copy in your repo.

**Under the hood.** Reproducible, Sigstore-signed wheels published to PyPI from CI via OIDC Trusted
Publishing (public repo only), a fail-closed release pipeline that won't tag on a red matrix, and
internal refactors (`cli`/`mcp` split into packages) with no behavior change. Local-first, no
telemetry, Apache-2.0.

**Known issue** (fix scheduled for the next release): invoking `mokata-hook statusline` /
`session-start` by hand with stdin attached to a pipe that never closes can block until the pipe
does. Claude Code's own hook invocation (payload + EOF) is unaffected — normal use never hits this.

## [0.0.8] — 2026-07-01

**Fix: no duplicate Agent Skills when the plugin is installed.**

Fixed: `mokata setup claude` (the no-plugin path) now detects an installed mokata **plugin** and
**skips writing the project-scope Agent Skills**, since the plugin already provides them — running
both previously made Claude Code list every mokata skill twice (`mokata:<name>` from the plugin
plus a bare `<name>` from `.claude/skills/`). Detected via a `plugin.json` named `mokata` under
`~/.claude/plugins/`; the plan output says `Agent Skills: SKIPPED` when suppressed. Commands, hooks,
and MCP wiring are unchanged. No effect when the plugin isn't installed.

## [0.0.7] — 2026-07-01

**Agent Skills surface. No breaking changes; additive.**

Added: mokata's core capabilities now also register as Claude Code **Agent Skills** (which Claude
auto-engages from their `description`), alongside the existing `/mokata:*` slash commands. 14
skills (the 0.0.7 set — the curated catalog has since grown to 16) (`brainstorm`, `spec`, `develop`, `review`, `refine`, `test`, `debug`, `bug`, `optimize`,
`ship`, `onboard`, `govern`, `session`, `playbook`) ship as `skills/<name>/SKILL.md`, each
**rendered from the one command template** — a single source with a drift guard, so a skill can
never diverge from or duplicate its command. Installed by **both** paths: the plugin (`skills/` +
`"skills"` in `plugin.json`) and `mokata setup claude` (writes `.claude/skills/<name>/SKILL.md`,
removed cleanly by `mokata unsetup claude` without touching your own skills). Non-Claude harnesses
degrade clean (no skills surface).

## [0.0.6] — 2026-07-01

**Windows portability fix. No breaking changes; Linux/macOS behavior unchanged.**

The Windows CI matrix ran for the first time on the 0.0.5 re-cut and exposed two real,
Windows-only bugs (the prior green runs were Linux-only). Both are fixed:

Fixed:
- **SQLite memory backend held a file handle across operations** — a persistent connection
  kept `memory.db` open, so on Windows a tempdir teardown failed with
  `PermissionError: [WinError 32] … used by another process` (dozens of tests). The
  file-backed SQLite backend now uses a short-lived connection per operation (no OS handle
  outlives a call — also a real resource-leak fix); an in-memory (`:memory:`) DB keeps its
  connection, since it has no file to leak.
- **Text files written without an explicit encoding** landed as cp1252 on Windows (em-dash
  `—` → `0x97`), then the utf-8 read raised `UnicodeDecodeError`. Every text-mode file
  open/read/write now declares `encoding="utf-8"`.

Guarded:
- A lint test fails if any text-mode `open()` / `read_text` / `write_text` omits `encoding=`.
- A portability test exercises the memory store in a temp dir and asserts no lingering file
  handle (removable while the backend is alive) — reproducible on every OS.

## [0.0.5] — 2026-07-01

**Portable sessions, in-Claude-Code UX, every-agent reach & supply-chain trust.
No breaking changes.**

Fixed:
- **Hook invocation** — replaced the fragile `sh launch.sh → python3` hook chain with a
  PATH-resolved `mokata-hook` console entry point (the same reliable mechanism `mokata-mcp`
  uses). This fixed the `python3: command not found` pre-hook error class for PATH-resolved
  installs; the GUI-launched minimal-PATH variant was fully closed in 0.0.12, which resolves
  `mokata-hook` to an absolute path. `launch.sh` remains only as a last-resort pure-plugin fallback.

Added:
- **Portable / shareable sessions** — `mokata session push <tag>` / `pull <tag>` / `list` / `name`:
  package checkpoints + approach + in-progress brainstorm + relevant memory into a
  machine-path-free, versioned, **secret-scanned + human-gated** bundle (local file or shared
  transport); start on one machine, resume on another, or hand it to a teammate.
- **In-Claude-Code UX** — an always-on **stage badge** (statusline, on by default, merge-safe);
  pipeline flow legibility (gate verdicts, why-blocked + how-to-unblock, one-key gate responses,
  progress counters); the parallel-agent **lanes** view + `/mokata:progress` / `watch` / `govern`
  slash commands + MCP tools; **full command-surface parity** (every user command reachable in
  Claude Code, enforced by a CI parity gate); assisted **task decomposition** + parallel-plan
  confirm; a **brainstorm anti-drift anchor**; and the native **to-do widget** projection — all
  channel-specific renderers over one `RunProgress`.
- **Magical first-run + reconfigure** — an interactive `/mokata:setup` Q&A wizard (detect → wire →
  build → guardrails, human-gated) and a re-runnable `mokata reconfigure` to change what's wired.
- **Memory intelligence** — explainable retrieval (why a memory surfaced), memory-health nudges
  (stale / contradictory / unused), and auto-proposed guardrails from observed corrections
  (proposal-only, human-gated).
- **CI / PR check** — the completeness + spec-awareness gate as a reusable GitHub Action; a
  `/mokata:review` PR comment. Opt-in, degrade-clean.
- **Every agent** — in-harness surfaces for **Cursor, GitHub Copilot, Windsurf, Codex, Gemini CLI,
  and Aider** (not just Claude Code). Language coverage (Python/JS-TS/Go/Rust/Java) +
  Windows/macOS/Linux CI matrix. (A **VS Code extension** and a read-only **Copilot Chat `@mokata`**
  participant are **planned — not available**.)
- **Sharing** — publishable governed **community stacks** (`mokata stacks`): publish over git or
  the design vault, discover a reviewable versioned index, and adopt via the gated install path —
  **no telemetry**. (Team mode over a shared backend — `mokata team join`, shared memory, and the
  shared audit log — lands in 0.0.11.)

Hardened:
- **Supply-chain trust** — reproducible sdist+wheel, a **CycloneDX SBOM**, and a **Sigstore
  build-provenance attestation** at tag-time; all five CI workflows least-privilege + SHA-pinned.
- **Reliability** — a seeded fuzz/edge pass across the hot paths (no false-blocks); a
  **performance budget** (`mokata lat-check`) with measured per-operation latencies.
- **Release process** — `mokata release-check` **verifies version-consistency at the exact commit**
  before any tag; Pages deploy restricted to `main`.

## [0.0.4] — 2026-06-28

**Governance transparency, session lifecycle, portability & hardening. No breaking changes.**

Added:
- **`mokata govern`** — a self-contained, clickable local dashboard of the governed state: rules
  & guardrails (with line-budget), memory by kind with provenance, the read/write adoption ratio,
  and pending self-healing proposals — read-only.
- **`mokata audit --why`** — a what + decision + **why** timeline; every gate / deviation /
  spec-conflict / self-healing decision now records its rationale.
- **`mokata sessions` / `mokata resume`** — list past/active runs and resume from the last passed
  gate; plus a **mid-brainstorm checkpoint** so you can leave a brainstorm at any step and come
  back (the approach HARD-GATE still holds).
- **git-worktree isolation** — opt-in (`settings.execution.worktrees`): parallel/fanout tasks and
  paused/WIP sessions run in throwaway worktrees, auto-cleaned, degrade-clean without git.
- **Cross-harness portability** — a `Harness` boundary with **claude** (reference), **codex**, and
  **cowork** adapters; `mokata harness` shows the capability matrix; missing capabilities degrade
  clearly (never pretend). A "use mokata in Cowork" how-to.
- **`mokata version` / `mokata upgrade`** — offline version info; opt-in update check (the one
  outbound call, netguard-accounted); human-gated upgrade; `/mokata:version`.

Hardened:
- **Secret guard** — broadened to 18 credential formats + a seeded fuzz invariant; pure-hex
  digests / paths / URLs / UUIDs no longer false-positive (real secrets in context still block).
- **Repo/OSS hygiene** — Dependabot, CodeQL, Scorecard, CODEOWNERS.
- **Live-DB CI** — Postgres + pgvector + Neo4j service containers exercise the shared-memory /
  semantic / graph paths for real (the core stays dependency-free).
- **Docs** — README + CLI reference audited to match the full command surface, with a docs-vs-code
  drift guard test.

## [0.0.3] — 2026-06-28

**Wires up governance/token features that previously had no runtime path, plus a second
secret-guard precision fix. No breaking changes.**

Added / now reachable:
- **`mokata memory consolidate`** — surface proposal-only memory consolidations (merge/summarize/
  prune); read-only, applying stays the existing human-gated path.
- **`mokata skill author`** — author a skill via RED-GREEN-for-docs, written through the
  human-gated WriteGate.
- **`mokata playbook --dense`** — output-density compression of sub-agent handbacks
  (content-preserving, off by default; `settings.governance.output_density`).
- **Karpathy gates** now run per pipeline phase (toggleable via `settings.governance.karpathy.<id>`,
  audited), **lethal-trifecta gating** now guards a private outbound `vault push` (human-gated +
  logged), **rules-learning** now surfaces proposal-only rule promotions from recurring
  corrections in `mokata rules`, **per-task model routing** is available (opt-in via
  `settings.execution.model_routing`), and the SessionStart briefing emits a **cache-stable
  prefix**. All off-by-default / degrade-clean / human-gated where they write.

Fixed:
- **Secret guard precision** — the entropy layer no longer flags long file paths / URLs / UUIDs
  in content as secrets (it broke writes of any file containing a path); real-secret detection is
  unchanged. (Complements the 0.0.2 envelope fix.)

## [0.0.2] — 2026-06-27

**Critical fix.** The PreToolUse **secret-guard hook** scanned the entire hook payload —
including Claude Code's high-entropy `session_id` and `transcript_path` — which tripped the
secret detector and **blocked every Write/Edit/Bash call** for installed plugin users. The guard
now parses the PreToolUse envelope and scans **only the tool's content and target path**, never
the envelope metadata. Real-secret detection is unchanged (secrets in a command, file content, or
a `.env`/`.pem` path still hard-block); `--text`/`--path` usage and raw-text scanning are
preserved. Added regression tests for the envelope path. No feature changes.

## [0.0.1] — 2026-06-27

The inaugural public release — the full feature set, built clean-room, local-first, Apache-2.0.
A spec-driven, test-first framework for Claude Code with a real codebase **knowledge graph**,
persistent **self-healing, shareable memory**, and **human-gated, audited governance** as its
spine.

### Spine, knowledge & engine
- **Spine.** Stack manifest + schema, capability router with declared fallback, tool detection +
  graceful degradation, sub-2k-token SessionStart briefing, unified config/constitution surface,
  `mokata init`; capability-negotiation + BYO-tool adapter contracts; MCP registry/discovery.
- **Knowledge graph.** Adopted codebase-graph adapter with a grep floor; typed structural queries
  (callers/callees/implementers/imports/blast-radius); incremental re-index with staleness
  surfacing; `@lat` drift anchors / `lat-check`. **External Neo4j adapter** — wire a team graph as
  the `code_graph` provider (env-var credentials), degrade-clean to grep.
- **Engine & TDD.** 7-phase pipeline (brainstorm → analysis → strawman → pre-mortem → probes →
  completeness gate → emit); provable completeness gate (every AC maps to a test, RED before
  GREEN); spec persisted + spec-persisted precondition; **anti-assumption / ground-in-code**
  discipline; per-run execution-mode selector (sequential default / parallel: fresh-subagent
  isolation + two-stage review + fan-out, degrade-safe).

### Memory — the institutional brain
- Persistent / decision / **typed** memory (rule · guardrail · best-practice · context ·
  reference), on by default; self-healing by surfacing old→new diffs; per-type toggles.
- **Tiered retrieval** — lexical floor + graph-proximity + semantic (pluggable embedder / pgvector
  vector backend), fused + ranked, frugal top-k, degrade-clean.
- **Sharing** — `memory export`/`import` (file), `memory migrate` (sqlite ↔ obsidian ↔ postgres),
  and a team-shared **Postgres** store whose schema mokata owns (`mokata_memory`).
- **Guided capture** — `/mokata:onboard` LLM-processes rules/guardrails/conventions/docs/context
  into typed, human-gated memory that the skills reference just-in-time.
- **Team design vault** — push a named brainstorm-plan/spec → teammates search → pull → review
  (versioned, gated, secret-scanned).

### Governance, safety & UX
- **Spec-awareness / regression guard** — a change is checked against saved specs + decisions and
  raised (deviation gate, human-gated, logged) before it can break them.
- **Plan-adherence deviation gate**; **universal human-gated writes** (every code/memory/config
  write through one `WriteGate`: secret-scan hard-block → approval → commit → audit ledger);
  reversible + resumable; local-first, **zero telemetry**; per-adapter trust dials.
- **Run observability** — parallel-aware terminal lanes (`mokata progress --lanes`) and an opt-in
  self-contained clickable HTML dashboard (`mokata watch`); read-only, frugal, local-first.
- **Composability** — profiles (minimal/standard/full/custom), per-layer/tool toggles, standalone
  skills, mid-pipeline entry; verified `mokata ship` (green + ACs met + review passed, then
  human-chosen landing — never auto-merge).

### Notes
- **Early & stabilizing:** 0.0.1 is an early release of a fast-moving project; expect rapid
  iteration. Pin the version if you need stability.
- No required runtime dependencies — `jsonschema`, `mcp`, `postgres` (psycopg), and `neo4j` are
  optional extras, each lazily imported and degraded over. The suite passes with `jsonschema`
  both absent and present.
- Clean-room throughout: no dependency on, or text copied from, any other framework
  (Apache-2.0, under MoStack).

[0.0.18]: https://github.com/JasGujral/mokata-oss/releases/tag/v0.0.18
[0.0.17]: https://github.com/JasGujral/mokata-oss/releases/tag/v0.0.17
[0.0.16]: https://github.com/JasGujral/mokata-oss/releases/tag/v0.0.16
[0.0.15]: https://github.com/JasGujral/mokata-oss/releases/tag/v0.0.15
[0.0.14]: https://github.com/JasGujral/mokata-oss/releases/tag/v0.0.14
[0.0.13]: https://github.com/JasGujral/mokata-oss/releases/tag/v0.0.13
[0.0.12]: https://github.com/JasGujral/mokata-oss/releases/tag/v0.0.12
[0.0.11]: https://github.com/JasGujral/mokata-oss/releases/tag/v0.0.11
[0.0.1]: https://github.com/JasGujral/mokata-oss/releases/tag/v0.0.1
