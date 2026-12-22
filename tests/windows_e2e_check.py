"""CAN A USER ACTUALLY RUN MOKATA HERE? — the end-to-end a green unit suite does not answer.

    python tests/windows_e2e_check.py [--keep]

Not a unit test, and deliberately not discoverable as one (the filename does not match
`test*.py`). Its sibling is `tests/hook_execution_check.py`, which exists for the same reason: a
suite full of correctly-spelled assertions proves that the suite agrees with itself. It does not
prove that the installed package starts, that the server answers, or that a write lands.

⭐ WHY THIS EXISTS NOW. Every current mokata user is on Windows. `ci.yml` already runs `mokata
init` + `mokata playbook` on `windows-latest`, so the CLI's happy path is covered — but the MCP
server has NEVER been observed starting on Windows by anything in this repo. `hooks-execute`
proves the hook shims block; `ci.yml`'s MCP step BUILDS the server object in-process and never
spawns it. "The server can be constructed" and "the server answers a client on stdio" are
different facts (doc 85 §7g), and only the second is what a user has.

WHAT IT DRIVES, in the order a user meets it:

    1  the console entry point `mokata-mcp` SPAWNS as a real subprocess on stdio;
    2  it answers `initialize`;
    3  it answers `tools/list` with a plausible tool count — asserted against a FLOOR, not an
       exact number, because the count moves every release and an exact pin would fail for the
       one reason that is not a defect;
    4  `remember` PROPOSES and writes nothing (P2 — the human gate, on the platform where the
       gate has never been exercised);
    5  the approval is recorded through the library (`approval.approve`) in the installed
       interpreter — 0.0.30 TR-1 (J15) deleted `mokata approve --yes`; the CLI approval now takes
       the person's passphrase at a real terminal, which a CI runner does not have, so the
       passphrase prompt itself is NOT exercised here (a Windows cell, not run in CI);
    6  the re-call COMMITS;
    7  `recall` RETURNS THE VALUE. ⭐ This is the step the whole file is for: a memory that is
       written under one path spelling and searched for under another comes back empty, and an
       empty recall is indistinguishable from "nothing was remembered". That is precisely the
       failure the NAME/PATH invariant exists to make impossible, and it is invisible to every
       assertion that runs on one platform.

Exit 0 on success; exit 1 with the failing step named. Every step prints, so a CI log reads as a
sequence rather than as a verdict.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading

#: The tool count is a FLOOR, never an equality. Since 0.0.31 (R4, tiers) the first `tools/list`
#: is the CORE tier only (27 of 74 since 0.0.32 R2; `tools_load` adds the rest): a release that adds a
#: core tool must not red this, and one that loses most of them must. This file runs only on a probe
#: branch, so `test_windows_e2e_check_reads_utf8.TheFloorClearsTheCoreTier` holds the number on every OS.
MIN_TOOLS = 20

#: The tools this check actually drives, asserted present by name. A count alone stays green
#: through a swap — the same reason `THE_WORKFLOWS` is a list of names and not a number.
REQUIRED_TOOLS = ("remember", "recall")

SUBJECT = "windows-probe-canary"
VALUE = "the name/path invariant landed and was probed on windows"

READ_TIMEOUT = 30.0


class StepFailed(RuntimeError):
    """A named step did not do what a user needs it to do."""


def _say(step, detail=""):
    print("  %-34s %s" % (step, detail), flush=True)


def resolve(program):
    """The ABSOLUTE path of a console entry point, or a named failure.

    ⚠ NOT A BARE NAME IN AN ARGV, and the guard that made this so is
    `test_windows_shell_and_paths.TestNoSpawnResolvesThroughSystem32`, which reddened the moment
    this file first spawned `mokata-mcp` by name. Two reasons, and only the first is about
    hijacking:

      * a bare `argv[0]` on Windows resolves through the System32 search before PATH, so a name
        this tree spawns must be one nothing in System32 shadows — a question a human answers
        once, per name, in a declared set;
      * `mokata-mcp` on Windows is `mokata-mcp.exe` in the interpreter's `Scripts/` directory.
        Resolving it explicitly means "pip put no script on PATH" reports AS ITSELF instead of as
        a server that would not start — which is the precise failure the console-entry-point
        design exists to prevent (see `hook_cli`'s header), and therefore the last failure this
        check should be vague about.
    """
    found = shutil.which(program)
    if not found:
        raise StepFailed(
            "`%s` is not on PATH. pip installed the package but put no console script where the "
            "shell can find it — on Windows that means nothing in this product is runnable, and "
            "it is a packaging failure, not a server failure." % program)
    return found


class Server:
    """The real `mokata-mcp` console entry point, spawned as a subprocess and spoken to on stdio.

    A bounded reader, for the same reason `mcp_admin.handshake` has one: a server that starts and
    then says nothing would otherwise hang this check for the job's whole timeout, and a hang
    reports as an infrastructure problem rather than as the product defect it is.
    """

    def __init__(self, cwd, argv=None):
        self.proc = subprocess.Popen(
            argv or [resolve("mokata-mcp")], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE)
        # The server speaks UTF-8 on stdio (MCP). `text=True` alone decodes with the Windows ANSI
        # code page (cp1252), which cannot read the em dashes in `tools/list` — the reader thread
        # died of UnicodeDecodeError, looked like an EOF, and the check then waited for a server
        # that was alive and fine. That was the whole ten-minute "hang".
        # The protocol channel (stdout) is decoded STRICT: bytes that are not UTF-8 on an MCP
        # channel are a product defect and must fail the check by name (`_readline` reports the
        # exception), never be quietly turned into U+FFFD and pass. Only the stderr diagnostics —
        # shown to people — are decoded leniently.
        self._in = io.TextIOWrapper(self.proc.stdin, encoding="utf-8", write_through=True)
        self._out = io.TextIOWrapper(self.proc.stdout, encoding="utf-8", errors="strict")
        self._errs = io.TextIOWrapper(self.proc.stderr, encoding="utf-8", errors="replace")
        # stderr is drained from the first byte by its own thread: a server that writes more than a
        # pipe holds would otherwise block on stderr, and a failure report that READS stderr after
        # the fact would block for as long as anything (a child the server started) kept the pipe
        # open — which hung this check for the job's whole ten minutes with no output at all.
        self._err = []
        self._drain = threading.Thread(target=self._drain_stderr, daemon=True)
        self._drain.start()

    def _drain_stderr(self):
        try:
            for chunk in iter(self._errs.readline, ""):
                self._err.append(chunk)
        except (OSError, ValueError):
            pass

    def stderr_tail(self):
        return "".join(self._err)[-2000:]

    def _readline(self):
        holder = {}

        def _read():
            try:
                holder["line"] = self._out.readline()
            except Exception as exc:                          # pragma: no cover
                holder["exc"] = exc

        reader = threading.Thread(target=_read, daemon=True)
        reader.start()
        reader.join(READ_TIMEOUT)
        if reader.is_alive():
            raise StepFailed("the server did not answer within %.0fs — it started and then went "
                             "quiet, which is a different failure from not starting. stderr:\n%s"
                             % (READ_TIMEOUT, self.stderr_tail()))
        if "exc" in holder:
            raise StepFailed("reading the server's answer failed: %r" % (holder["exc"],))
        line = holder.get("line")
        if not line:
            try:
                code = self.proc.wait(timeout=READ_TIMEOUT)
            except subprocess.TimeoutExpired:
                code = None
            self._drain.join(5)
            raise StepFailed("the server closed its stdout without answering (exit code %s). "
                             "stderr:\n%s" % (code, self.stderr_tail()))
        return line

    def call(self, method, params=None, request_id=1):
        self._in.write(json.dumps({
            "jsonrpc": "2.0", "id": request_id, "method": method,
            "params": params or {}}) + "\n")
        self._in.flush()
        return json.loads(self._readline())

    def notify(self, method):
        self._in.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self._in.flush()

    def tool(self, name, arguments, request_id):
        """Call a tool and return its decoded JSON payload.

        MCP wraps a tool result in a content envelope of TEXT parts, so the payload arrives as a
        JSON document inside a string. Decoding it here rather than at each call site is what lets
        the steps below read as the user-facing sequence they are."""
        reply = self.call("tools/call",
                          {"name": name, "arguments": arguments}, request_id=request_id)
        if "error" in reply:
            raise StepFailed("tool %r returned an MCP error: %s" % (name, reply["error"]))
        parts = reply.get("result", {}).get("content", [])
        text = "".join(p.get("text", "") for p in parts if p.get("type") == "text")
        try:
            return json.loads(text)
        except ValueError:
            raise StepFailed("tool %r did not return JSON: %s" % (name, text[:400]))

    def close(self):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=10)
        except Exception:                                     # pragma: no cover
            try:
                self.proc.kill()
            except Exception:
                pass
        finally:
            # Release the pipes. A close can wait on a reader still inside `readline` (a child of
            # the server may hold a pipe open), so each runs on its own daemon thread and is
            # waited for briefly — cleanup must never be the thing that hangs the check.
            self._drain.join(5)
            for wrapper in (self._in, self._out, self._errs):
                closer = threading.Thread(target=lambda w=wrapper: w.close(), daemon=True)
                closer.start()
                closer.join(2)


def _run(argv, cwd):
    proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace",
                          stdin=subprocess.DEVNULL, timeout=180)
    return proc


def check(workdir):
    _say("host", "%s / %s / python %s" % (os.name, sys.platform, sys.version.split()[0]))

    # ---- 1 · the CLI scaffolds a repo -----------------------------------------------------
    mokata = resolve("mokata")
    _say("console entry points", "mokata -> %s" % mokata)
    init = _run([mokata, "init", "--profile", "standard", "--yes", "--path", workdir], workdir)
    if init.returncode != 0:
        raise StepFailed("`mokata init` exited %d:\n%s\n%s"
                         % (init.returncode, init.stdout[-2000:], init.stderr[-2000:]))
    if not os.path.isdir(os.path.join(workdir, ".mokata")):
        raise StepFailed("`mokata init` reported success and wrote no .mokata/ — the one case a "
                         "zero exit code must never be allowed to mean")
    _say("mokata init", "ok — .mokata/ exists")

    server = Server(workdir)
    try:
        # ---- 2 · the server starts and answers --------------------------------------------
        reply = server.call("initialize", {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "windows-e2e-check", "version": "0"}}, request_id=1)
        if "result" not in reply:
            raise StepFailed("`initialize` was not answered with a result: %s" % reply)
        server.notify("notifications/initialized")
        _say("mokata-mcp initialize",
             "ok — protocol %s" % reply["result"].get("protocolVersion"))

        # ---- 3 · it lists its tools -------------------------------------------------------
        listed = server.call("tools/list", request_id=2)
        tools = listed.get("result", {}).get("tools", [])
        names = {t.get("name") for t in tools}
        if len(tools) < MIN_TOOLS:
            raise StepFailed("the server listed only %d tools (floor is %d) — it started but is "
                             "not the server a user gets" % (len(tools), MIN_TOOLS))
        missing = [n for n in REQUIRED_TOOLS if n not in names]
        if missing:
            raise StepFailed("the server is missing the tools this check drives: %s" % missing)
        _say("mokata-mcp tools/list", "ok — %d tools" % len(tools))

        # ---- 4 · remember PROPOSES and writes nothing (P2) --------------------------------
        proposed = server.tool("remember", {
            "path": ".", "subject": SUBJECT, "value": VALUE,
            "memory_type": "decision"}, request_id=3)
        if proposed.get("committed") is not False:
            raise StepFailed("`remember` reported committed=%r on a first call — the human gate "
                             "did not hold, which is a P2 violation and not a portability bug"
                             % proposed.get("committed"))
        proposal_id = proposed.get("proposal_id") or proposed.get("awaiting_proposal_id")
        if not proposal_id:
            raise StepFailed("`remember` proposed nothing a human could approve: %s"
                             % json.dumps(proposed)[:600])
        _say("remember (proposes)", "ok — gated, id %s, nothing written" % proposal_id)

        # ---- 5 · the approval is recorded (library; no passphrase prompt on a runner) -------
        approved = _run([sys.executable, "-c",
                         "import sys; from mokata import approval; "
                         "approval.approve(sys.argv[1], sys.argv[2], actor='human:windows-e2e')",
                         workdir, proposal_id], workdir)
        if approved.returncode != 0:
            raise StepFailed("approval.approve(%s) exited %d:\n%s\n%s"
                             % (proposal_id, approved.returncode,
                                approved.stdout[-2000:], approved.stderr[-2000:]))
        _say("approval recorded", "ok")

        # ---- 6 · the re-call commits ------------------------------------------------------
        committed = server.tool("remember", {
            "path": ".", "subject": SUBJECT, "value": VALUE,
            "memory_type": "decision", "proposal_id": proposal_id}, request_id=4)
        if not committed.get("committed"):
            raise StepFailed("the approved re-call did not commit: %s"
                             % json.dumps(committed)[:600])
        _say("remember (commits)", "ok — the write landed")

        # ---- 7 · ★ recall returns it ------------------------------------------------------
        recalled = server.tool("recall", {"path": ".", "query": SUBJECT}, request_id=5)
        blob = json.dumps(recalled)
        if VALUE not in blob and SUBJECT not in blob:
            raise StepFailed(
                "★ RECALL DID NOT RETURN THE MEMORY THAT WAS JUST WRITTEN. This is the failure "
                "the NAME/PATH invariant exists to prevent: a value stored under one path "
                "spelling and searched for under another comes back empty, and an empty recall "
                "is indistinguishable from 'nothing was remembered'. Payload:\n%s" % blob[:1500])
        _say("recall", "ok — the value came back")
    finally:
        server.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true",
                        help="do not delete the scratch repo (for local poking)")
    args = parser.parse_args(argv)

    workdir = tempfile.mkdtemp(prefix="mokata-e2e-")
    print("END-TO-END: can a user run mokata here?  (scratch repo: %s)" % workdir, flush=True)
    try:
        check(workdir)
    except StepFailed as failure:
        print("\nFAILED: %s" % failure, file=sys.stderr, flush=True)
        return 1
    finally:
        if not args.keep:
            shutil.rmtree(workdir, ignore_errors=True)
    print("\nEND-TO-END OK — the installed package starts, the server answers, the gate holds, "
          "the write lands, and the recall returns it.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
