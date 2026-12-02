# Platform support (Windows · macOS · Linux)

mokata is a **first-class citizen on Windows, macOS, and Linux**. The core is pure-Python and
dependency-free, paths are built with `os.path`/`pathlib` (never a hard-coded `/`), temp files
go through `tempfile` (no `/tmp` literal), and file I/O is UTF-8 everywhere — so emojis and
non-ASCII content write correctly even under Windows' legacy code page.

## What's covered

| Area | Cross-platform behaviour |
|---|---|
| **Hooks** | Wired as the `mokata-hook` **console entry point** (Stage 53b) — a PATH-resolved executable, the same mechanism as the `mokata-mcp` server. No bare `python3`. `mokata setup` pins it to an **absolute** path in **exec form** (`{"command": …, "args": […]}`), which is spawned directly with no shell on any platform. The **plugin** route can't pin a path (its manifest is static), so it invokes a self-resolving shim, `hooks/mokata-hook-launch`, under an explicit `"shell": "bash"` — Git Bash on Windows, and a named error if it is absent. The shim runs the same ladder at hook time and, if nothing resolves, **fails loud (exit 1) naming `mokata setup claude`** instead of leaving a silently dead gate. `mokata doctor` reports any wired hook command that won't resolve. `mokata-hook-launch.cmd` ships beside the POSIX shim for direct `cmd.exe` use only — cmd.exe is **never** a hook shell, so `PATHEXT` completion of the extension-less path never happens on the hook path. |
| **Statusline** | The Claude Code `statusLine` is the same `mokata-hook statusline` console entry — no shell dependency. |
| **Command lines through `cmd.exe` (Windows)** | A wrapped statusLine (`statusline --wrap`) and the baseline command (`settings.baseline.test_command`) are run by `cmd /c`, which searches the current directory (the repository) before PATH. So on Windows mokata reads the line itself and every program in it is **resolved or refused**: each command of an `&` / `&&` / `|` / `\|\|` chain is resolved from PATH only and handed to cmd as its quoted absolute path; cmd's own builtins (`cd`, `echo`, …) and an explicit path (`.\gradlew.bat`, `tools\x`) run as written. Refused, with the line, the reason and the fix: a program **not on PATH**; a control character (CR, LF, NUL, …); a `%VAR%` or `!VAR!` expansion (write the program and value themselves); an unquoted `^` or `( … )` group; `call`, `start`, `if` or `for`; a shell host such as `powershell` or `cmd` as the program. A refused statusLine shows `mokata: statusLine refused` with the command to run in its place, the baseline reports NOT RUN, and `mokata doctor` lists every refused line with its fix. A program that is itself a `.bat`/`.cmd` on PATH runs with the repository as its working directory, so the commands *inside* that batch file are cmd's to resolve, not mokata's. |
| **Paths & separators** | All state, `temp_local/`, bundle, and dashboard paths use `os.path.join`; nothing assumes `/`. |
| **Portable bundles** | The machine-path-free invariant strips **Windows** absolute paths (`C:\…`, UNC `\\host\…`) and POSIX paths alike — a bundle built on one OS resumes cleanly on another. |
| **Usernames** | Provenance/author fields resolve via `getpass.getuser()`, which reads `%USERNAME%` on Windows (not just `$USER`). |
| **Encoding / line endings** | Files are read/written as UTF-8; line-oriented parsing uses `splitlines()`, tolerant of `LF` and `CRLF`. |

`launch.sh` remains a **POSIX last-resort fallback only** — used solely by a pure
plugin-without-pip install where the `mokata-hook` console script isn't present. The normal,
pip-installed path never touches it.

## Harness support — only Claude Code wires hooks

Cross-platform is not the same question as cross-*harness*. mokata's hooks are a **Claude Code**
capability: `claude` is the only harness that declares `hooks` in the
[capability matrix](cli.md#mokata-harness-name) (`mokata harness`).

| Harness | commands | hooks | context injection | subagents |
|---|:--:|:--:|:--:|:--:|
| `claude` | ✓ | **✓** | ✓ | ✓ |
| `cowork` | ✓ | — | ✓ | ✓ |
| `codex` · `cursor` · `copilot` · `windsurf` · `gemini` | ✓ | — | ✓ | — |
| `aider` | — | — | ✓ | — |

**What that means concretely:** on every harness *except* Claude Code the `gate-guard` is never
wired. <!-- mokata:claim:RUN-GATES:start -->The four run-state gates (`approach-approval`, `no-code-without-failing-test`, `spec-persisted` and `spec-scope`) block the agent's own code edits in Claude Code, while a run is active and the hooks are wired, and enforce nothing in any other harness. What Claude Code hooks enforce, and when: [mokata.ai/security](https://mokata.ai/security/#what-claude-code-hooks-enforce-and-when).<!-- mokata:claim:RUN-GATES:end --> A missing capability degrades with a clear message rather than pretending. The `secret-guard`
is the same hook mechanism, so it too is only enforced where `hooks` is declared; mokata's other
secret layers (the WriteGate's scan of a write's content) still refuse a secret. The engine itself is
harness-agnostic: a missing capability degrades clearly and is named; a harness without hooks is `advisory`, and its native edits are not blocked by those gates.

## CI coverage

Every push and PR runs the **full unit + integration suite on `ubuntu-latest` and
`windows-latest`**, on Python 3.12, across both the `jsonschema`-present and
`jsonschema`-absent legs. (macOS runners bill at 10× and are dropped from the matrix.) A
regression on either OS fails the build.

**The declared floor IS the gate Python.** mokata requires Python 3.12 or newer
(`requires-python = ">=3.12"`), and every gate leg runs 3.12, so every push and PR tests the
floor on both operating systems and both dependency states. On an older Python, pip refuses to
install mokata, and every launcher (the plugin's hooks and `mokata-launch`) and `import mokata`
itself say "mokata needs Python 3.12 or newer" and name the Python they found.

To exercise the floor locally, use the provisioner rather than whatever Python is on your
PATH — see [running the tests](../developer-guide.md#running-the-tests-both-jsonschema-states).

## Manual-verification leg

Like the [live-DB integration leg](../how-to/configure-storage-backends.md), behaviour that
requires a *real* Windows **process** — e.g. an interactive Claude Code session launching a hook
on Windows — is **proven by the Windows CI matrix leg**, not on a contributor's local box. Local
test runs assert the same behaviour OS-agnostically (path joins, separator-agnostic basename,
the machine-path-free bundle on Windows-style paths, the `mokata-hook` command shape) so the
suite is green on whatever OS you develop on, and the matrix confirms the real Windows run.

⚠ **A CI runner is not a desktop, and one Windows behaviour is outside what that leg can prove.**
mokata's attention channel plays a sound on Windows through `winsound.MessageBeep`. CI can prove
the arm is reached and calls what it says it calls; it cannot prove a sound came out. `MessageBeep`
reports nothing about a muted device, an absent audio endpoint or a session with no mixer, and no
headless runner has any of those to begin with. **The Windows sound arm is therefore *called*, not
*verified*** — no human has yet heard it on a real Windows machine, and this page will say so until
one has. Windows ships **no visual notification** at all; see
[`ux.notify`](manifest.md#settings-the-generic-toggle-store).
