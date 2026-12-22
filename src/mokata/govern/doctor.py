"""K5 — `mokata doctor`.

Validate the stack and report problems: an invalid manifest, capabilities with no present
provider (missing deps), broken adapters, role conflicts (resolved by precedence), bad
trust levels, and oversized rule tiers. Read-only diagnosis built on the existing
schema validator, router, adapter contract, and rules.
"""

from __future__ import annotations
from ..swallow import swallowed

import os
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from .. import schema
from ..adapters import overlapping_capabilities, validate_adapter
from ..manifest import ManifestError
from .rules import load_rules, validate_caps
from .trust import TRUST_LEVELS, TRUST_SETTINGS_KEY


@dataclass
class DoctorFinding:
    severity: str            # "error" | "warning" | "info"
    code: str
    detail: str


@dataclass
class DoctorReport:
    findings: List[DoctorFinding] = field(default_factory=list)
    graph_hint: str = ""          # Stage 25 Part B — actionable code-graph guidance
    mode_report: str = ""         # TM.S1 — run mode + the team-readiness preflight
    degrade_report: str = ""      # D5 — what degraded this session (the emitted-notice registry)

    @property
    def errors(self) -> List[DoctorFinding]:
        return [f for f in self.findings if f.severity == "error"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def render(self, *, ascii_only: bool = False, color: bool = False) -> str:
        """Presentation only — the same findings, laid out through the shared box/table + colour
        helpers so doctor reads like every other mokata surface. `ascii_only` swaps the Unicode
        box for a pure-ASCII one; `color` (opt-in, gated) tints the pass/fail status line. The
        content (every finding's severity/code/detail, the graph hint) and `ok`/exit are unchanged.
        Both default OFF so existing callers (and MCP/JSON consumers) get deterministic plain text."""
        from ..legibility import green, red, table
        if not self.findings:
            body = green("mokata doctor: all checks passed.", color=color)
        else:
            rows = [(f.severity, f.code, f.detail) for f in self.findings]
            grid = table(("severity", "code", "detail"), rows, ascii_only=ascii_only)
            status = (green("OK", color=color) if self.ok
                      else red("PROBLEMS FOUND", color=color))
            body = "\n".join([f"mokata doctor: {len(self.findings)} finding(s):", grid, status])
        if self.mode_report:
            body += f"\n\n{self.mode_report}"
        if self.degrade_report:
            body += f"\n\n{self.degrade_report}"
        if self.graph_hint:
            body += f"\n{self.graph_hint}"
        return body


@dataclass
class CoverageRow:
    kind: str        # "wiring" (harness capability) | "capability" (declared manifest need)
    name: str        # the harness capability, or the capability need
    status: str      # "pass" | "degraded" | "fail"
    detail: str


@dataclass
class CoverageMatrix:
    """R13 — the COMPLETE coverage matrix: every harness wiring point + every declared
    capability, each classified pass / degraded / fail. Read-only and presentation-only; it
    reuses the SAME `router.resolve()` diagnose() uses (one source of truth — never a second,
    divergent derivation of capability status)."""

    rows: List[CoverageRow] = field(default_factory=list)

    def render(self, *, ascii_only: bool = False, color: bool = False) -> str:
        """Render through the A4 legibility.table() layer, colour-gated (green pass / dim
        degraded / red fail). `ascii_only` gives a pure-ASCII, zero-escape table when piped."""
        from ..legibility import dim, green, red, table
        color = color and not ascii_only

        def paint(status: str) -> str:
            if status == "pass":
                return green(status, color=color)
            if status == "fail":
                return red(status, color=color)
            return dim(status, color=color)

        rows = [(r.kind, r.name, paint(r.status), r.detail) for r in self.rows]
        grid = table(("kind", "capability", "status", "detail"), rows, ascii_only=ascii_only)
        n_fail = sum(1 for r in self.rows if r.status == "fail")
        n_deg = sum(1 for r in self.rows if r.status == "degraded")
        header = (f"mokata doctor — coverage matrix "
                  f"({len(self.rows)} checks, {n_fail} fail, {n_deg} degraded):")
        return "\n".join([header, grid])


def _classify_capability(surface: Any, need: str) -> tuple:
    """Classify one declared capability need using the SAME `router.resolve()` diagnose() uses
    — the (status, detail) is READ from the resolver's own Resolution, never re-derived a second
    way (the T2 'no re-derivation' lesson). Degrades clean: an unroutable/bad capability is
    'fail', never a crash. The 'fail' case is exactly what diagnose() flags missing-provider /
    bad-capability for, so the two can never diverge."""
    try:
        res = surface.router.resolve(need)
    except ManifestError as exc:
        return "fail", str(exc)                      # diagnose(): "bad-capability"
    if not res.available:
        tried = ", ".join(t for t, _ in res.attempted) or "none"
        return "fail", f"no present provider (tried: {tried})"   # diagnose(): "missing-provider"
    if res.degraded:
        return "degraded", res.summary()             # available via a fallback — observable degrade
    return "pass", res.summary()


def coverage_matrix(surface: Any) -> CoverageMatrix:
    """Build the R13 coverage matrix: every declared harness wiring point (HARNESS_CAPABILITIES)
    + every declared capability need, classified pass / degraded / fail. Capability rows reuse
    `_classify_capability` (the same resolver diagnose() uses), so the matrix and diagnose() are
    one source of truth. Read-only; degrades clean (never crashes on an unresolvable capability)."""
    from ..harness import HARNESS_CAPABILITIES, claude_code_harness

    rows: List[CoverageRow] = []

    # 1) harness wiring points — the reference harness supports all four; a harness LACKING one
    #    degrades clean (the boundary returns degraded, never a crash), so absent -> 'degraded'.
    h = claude_code_harness()
    for cap in HARNESS_CAPABILITIES:
        supported = h.supports(cap)
        rows.append(CoverageRow(
            "wiring", cap,
            "pass" if supported else "degraded",
            f"harness '{h.name}' " + ("wires" if supported
                                      else "lacks — degrades clean") + f" '{cap}'"))

    # 2) capability needs — SAME resolver diagnose() uses (one source of truth).
    for need in surface.manifest.capabilities:
        status, detail = _classify_capability(surface, need)
        rows.append(CoverageRow("capability", need, status, detail))

    return CoverageMatrix(rows)


def calibration_drift_findings(surface: Any) -> List[DoctorFinding]:
    """R11 — surface any logged token-estimate calibration DRIFT: a real `actual` that exceeded
    the chars/4 estimate's safety margin (the estimate under-counted, threatening the 2k budget
    claim). Read-only and guarded: any ledger issue -> no findings, never an exception, and no
    ledger dirs are created (only reads an existing ledger). A 'warning' (observability, not a
    setup-breaking error) so doctor's ok/exit semantics stay reserved for real blockers."""
    try:
        import os

        from .. import TEMP_LOCAL_DIRNAME
        from .ledger import AUDIT_DIRNAME, LEDGER_FILENAME, AuditLedger
        from .tokens import CALIBRATION_KIND
        path = os.path.join(surface.mokata_dir, TEMP_LOCAL_DIRNAME, AUDIT_DIRNAME,
                            LEDGER_FILENAME)
        if not os.path.exists(path):
            return []                       # nothing logged yet — no drift to report
        entries = AuditLedger(path).entries()
    except (OSError, ValueError):
        # An unreadable (OSError) or unparseable (json.JSONDecodeError <: ValueError) ledger. No
        # drift can be reported, and the INTEGRITY of that same ledger is reported loudly next door
        # by `ledger_integrity_findings` — so this stays quiet rather than say the same thing twice.
        return []
    out: List[DoctorFinding] = []
    for e in entries:
        if e.get("kind") != CALIBRATION_KIND or not e.get("over_margin"):
            continue
        ctx = e.get("context", "?")
        ratio = e.get("ratio")
        ratio_txt = f"{ratio:.2f}" if isinstance(ratio, (int, float)) else str(ratio)
        out.append(DoctorFinding(
            "warning", "calibration-drift",
            f"token estimate under-counted in '{ctx}': actual {e.get('actual')} > "
            f"estimate {e.get('estimate')} (ratio {ratio_txt}) — chars/4 safety margin blown"))
    return out


def token_calibration_findings(surface: Any) -> List[DoctorFinding]:
    """H-2 — report the MEASURED `chars/4` constant per model, which is the one reader
    `memory_stats.calibration` has, and it is a human one.

    ⛔ **IT EXISTS BECAUSE A WRITTEN-AND-NEVER-READ FIELD IS A DEFECT THIS BACKLOG ALREADY
    CARRIES A ROW ABOUT** (`DEGRADE-DETAIL-IS-COMPUTED-BY-38-SITES-AND-SHOWN-BY-NONE`). The
    calibration hook would otherwise populate a number on every file-mutating tool call that
    nothing on earth displays.

    ⭐ **AND IT IS A DIFFERENT FACT FROM `calibration_drift_findings` NEXT DOOR, which is why
    §7f does not condemn the pair.** That one reads the LEDGER and warns about ONE observation
    window whose actual blew the margin. This reads the running AGGREGATE — the constant itself,
    over every window — and reports it whether or not it is in trouble, because *"the margin is
    holding at 0.91 over 40k tokens"* is the measurement P16 asked for and no warning can carry
    it. One finding, not one per model, so a long-lived repo does not turn doctor into a table.

    ⚠ A model under the publish floor is REPORTED AS UNDER THE FLOOR, never as a ratio of its
    noisy totals (§7g). `info`, so doctor's ok/exit semantics stay reserved for real blockers;
    read-only and guarded, and it creates nothing."""
    try:
        from .. import TEMP_LOCAL_DIRNAME
        from ..memory.store_types import MEMORY_STATS_KEY
        from ..state import StateStore
        from ..tdd_state import STATE_DIRNAME
        from .calibration import CALIBRATION_MIN_ESTIMATE_TOKENS, calibration_of
        # The KEY resolves the filename, so renaming the state key cannot orphan this reader
        # while leaving it green on a file nobody writes any more.
        store = StateStore(os.path.join(surface.mokata_dir, TEMP_LOCAL_DIRNAME, STATE_DIRNAME))
        if not store.exists(MEMORY_STATS_KEY):
            return []                       # nothing measured yet — not a finding
        rows = calibration_of(store.read(MEMORY_STATS_KEY))
    except (OSError, ValueError, AttributeError, ImportError):
        # Unreadable or unparseable state. The INTEGRITY of mokata's state is not this
        # function's subject, and reporting "I could not read it" here would say the same thing
        # the state surfaces already say when they degrade.
        return []
    if not rows:
        return []
    parts: List[str] = []
    for model, rec in sorted(rows.items()):
        ratio = rec.ratio
        if ratio is None:
            parts.append(f"{model}: {rec.estimate_total} est tokens over {rec.samples} message(s)"
                         f" — under the {CALIBRATION_MIN_ESTIMATE_TOKENS}-token floor to publish"
                         " a ratio")
        else:
            verdict = "margin BLOWN" if rec.over_margin else "margin holding"
            parts.append(f"{model}: actual/estimate {ratio:.2f} over {rec.estimate_total} est "
                         f"tokens / {rec.samples} message(s) — {verdict}")
    return [DoctorFinding("info", "token-calibration",
                          "measured chars/4 calibration — " + "; ".join(parts))]


def ledger_integrity_findings(surface: Any) -> List[DoctorFinding]:
    """MS.S3 — walk the audit ledger's hash-chain and surface a BREAK (a tampered/removed/truncated
    entry): the ledger is the proof substrate for every gate claim (P16), so a broken chain means
    the trust record is no longer verifiable. This is the `verify` CLI surface — the doctor, the
    existing read-only health command that already reads the ledger, is the least-surface home (no
    new subcommand). Read-only and guarded: any ledger issue -> no finding, never an exception, and
    no ledger dirs are created (only reads an existing ledger). A legacy pre-chain ledger verifies
    intact (its unhashed prefix is a boundary, not a break), so this never false-positives.

    D5 — the WORST CASE this used to hide: a corrupt/truncated ledger LINE made `verify()` raise
    (`json.JSONDecodeError` out of `AuditLedger.entries`), the broad catch returned `[]`, and `[]`
    from this function means exactly one thing to every reader — "the chain is intact". So the one
    state a tamper-evident record exists to reveal (an unverifiable ledger) rendered as a clean bill
    of health. It now reports `ledger-unverifiable` as an ERROR: doctor must not crash, but "I could
    not check" is a finding, never a pass."""
    try:
        import os

        from .. import TEMP_LOCAL_DIRNAME
        from .ledger import AUDIT_DIRNAME, LEDGER_FILENAME, AuditLedger
        path = os.path.join(surface.mokata_dir, TEMP_LOCAL_DIRNAME, AUDIT_DIRNAME,
                            LEDGER_FILENAME)
        if not os.path.exists(path):
            return []                       # nothing logged yet — no chain to verify
        report = AuditLedger(path).verify()
    except (OSError, ValueError) as exc:
        # OSError = the ledger could not be READ; ValueError (json.JSONDecodeError) = a line is
        # present but unparseable. Either way the hash-chain check DID NOT RUN.
        return [DoctorFinding(
            "error", "ledger-unverifiable",
            f"the audit ledger could NOT be verified ({type(exc).__name__}) — the hash-chain "
            f"tamper check did not run, so the trust record is UNVERIFIED. This is NOT a clean "
            f"chain: it is no answer at all. Restore/regenerate the audit ledger under "
            f"`.mokata/temp_local/`, then re-run `mokata doctor`")]
    if report.intact:
        return []
    return [DoctorFinding(
        "error", "ledger-chain-break",
        f"audit ledger hash-chain broken at seq {report.first_break_seq}: {report.reason} — "
        f"the tamper-evident trust record is compromised (`mokata doctor` verified the chain)")]


def secret_ignore_findings(surface: Any) -> List[DoctorFinding]:
    """SECRET-IGNORE (f) — name the ACTIVE ignore count, so suppressions cannot accumulate
    invisibly. Suppressed is not the same as forgotten: an entropy-layer false positive that was
    recorded once and never looked at again is how a suppression list rots into a hole.

    INFO, not an error: a recorded false positive is the feature WORKING, and it is already
    reviewable in the PR diff. Two things are louder than that:
      * a TAMPERED/unreadable store is an ERROR — no ignore in it is being honoured, so the user
        believes they have a road out and does not;
      * STALE entries (their target file is gone) are named in the same finding, because they are
        the no-TTL hygiene answer: entries expire on CONTENT, not on a clock, and this is where
        that expiry becomes visible.

    Read-only and guarded — never creates the file, never raises."""
    try:
        import os

        from .secret_ignore import IGNORES_FILENAME, IgnoreStore, TamperedIgnoreFile
        path = os.path.join(surface.mokata_dir, IGNORES_FILENAME)
        if not os.path.exists(path):
            return []                       # no ignores recorded — nothing to say (P8)
        root = os.path.dirname(surface.mokata_dir)
        try:
            store = IgnoreStore.load(root)
        except TamperedIgnoreFile as exc:
            return [DoctorFinding("error", "secret-ignores-tampered", str(exc))]
    except (OSError, ImportError, AttributeError) as exc:
        return [DoctorFinding(
            "error", "secret-ignores-unverifiable",
            f"the secret-scan ignore list could NOT be read ({type(exc).__name__}) — whether "
            f"any secret finding is being suppressed in this repo is UNKNOWN. That is not a "
            f"clean bill of health. Check `.mokata/{IGNORES_FILENAME}`")]
    entries = store.entries()
    if not entries:
        return []
    inert = store.inert()
    detail = (f"{len(entries)} secret-scan ignore(s) active — entropy-layer guesses suppressed "
              f"for one exact string in one exact file each (`mokata secret ignores` lists them "
              f"with their reasons). A recognised credential shape is never ignorable")
    if inert:
        detail += (f". {len(inert)} is/are INERT — that string is no longer flagged in that "
                   f"file, so they suppress nothing; remove them with "
                   f"`mokata secret ignore --remove`")
    return [DoctorFinding("info", "secret-ignores", detail)]


def windows_shim_findings(root: str, home: Any, hooks: List[Any]) -> List[DoctorFinding]:
    """0.0.25 `WIN-SHIM-WIRED` — mokata's harness commands wired to a `.bat`/`.cmd` SHIM.

    pyenv-win puts `shims\\mokata-hook.bat` first on PATH, and setup before 0.0.25 wired whatever
    `which` returned. Every launch of a `.bat` goes through `cmd.exe`, so the statusLine (re-run
    on every UI refresh), each hook and the MCP server open a visible cmd window — continuously,
    whether or not the IDE is open (reported by Jas, 2026-10-19). The commands DO resolve and the
    gates DO fire, so this is a warning, not an error; the one fix is re-running setup, which now
    wires the real `.exe`. Reads files only; spawns nothing."""
    import json as _json
    from ..harness_merge import is_windows_shim
    from ..hook_wiring import SETUP_REMEDY
    hits: List[str] = []
    for h in hooks:
        if is_windows_shim(h.program):
            hits.append(f"{h.event} hook → {h.program}")
    home_dir = str(home) if home else os.path.expanduser("~")
    for path in (os.path.join(root, ".claude", "settings.json"),
                 os.path.join(root, ".claude", "settings.local.json"),
                 os.path.join(home_dir, ".claude", "settings.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                cmd = ((_json.load(fh).get("statusLine") or {}).get("command") or "")
        except (OSError, ValueError, AttributeError):
            continue
        if "mokata" in cmd and any(t.strip('"').lower().endswith((".bat", ".cmd"))
                                   for t in cmd.split()):
            hits.append(f"statusLine → {cmd} ({path})")
    try:
        with open(os.path.join(root, ".mcp.json"), encoding="utf-8") as fh:
            srv = ((_json.load(fh).get("mcpServers") or {}).get("mokata") or {})
        if is_windows_shim(str(srv.get("command") or "")):
            hits.append(f"MCP server → {srv.get('command')} (.mcp.json)")
    except (OSError, ValueError, AttributeError):
        pass
    if not hits:
        return []
    hits = sorted(set(hits))
    return [DoctorFinding(
        "warning", "windows-shim-wired",
        "mokata is wired through a Windows script shim (.bat/.cmd — e.g. pyenv-win's), so every "
        "statusLine refresh, hook and MCP start runs through cmd.exe and flashes a cmd window: "
        + "; ".join(hits[:4]) + (f" (+{len(hits) - 4} more)" if len(hits) > 4 else "")
        + f". Fix: run `{SETUP_REMEDY}` (it now wires the real .exe), then restart Claude Code")]


def _wrapped_statusline(command: str) -> str:
    """The user's own line inside mokata's `statusline --wrap '<line>'` command, else ""."""
    import shlex
    try:
        words = shlex.split(command)
    except ValueError:
        return ""
    for i, w in enumerate(words[:-1]):
        if w == "--wrap":
            return words[i + 1]
    return ""


def windows_command_line_findings(root: str, home: Any = None, baseline: Optional[str] = None,
                                  *, nt: Optional[bool] = None,
                                  env: Optional[Dict[str, str]] = None) -> List[DoctorFinding]:
    """Ruling D16 (0.0.29 lane B, round-4 verifier M1) — every wrapped statusLine or baseline
    line the Windows cmd guard (`quiet_spawn.win_shell_line`) REFUSES, with the line, the reason
    and the fix, so a refused line never degrades silently. Windows only (elsewhere nothing is
    refused); reads files and PATH, spawns nothing."""
    is_nt = (os.name == "nt") if nt is None else nt
    if not is_nt:
        return []
    import json as _json
    from ..quiet_spawn import CmdLineRefused, win_shell_line
    lines: List[tuple] = []
    home_dir = str(home) if home else os.path.expanduser("~")
    for path in (os.path.join(root, ".claude", "settings.json"),
                 os.path.join(root, ".claude", "settings.local.json"),
                 os.path.join(home_dir, ".claude", "settings.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                cmd = ((_json.load(fh).get("statusLine") or {}).get("command") or "")
        except (OSError, ValueError, AttributeError):
            continue
        wrapped = _wrapped_statusline(cmd) if isinstance(cmd, str) else ""
        if wrapped:
            lines.append(("statusLine", f"the wrapped line in {path}", wrapped,
                          "the statusLine shows `mokata: statusLine refused` in its place"))
    if baseline:
        lines.append(("baseline", "`settings.baseline.test_command`", baseline,
                      "`mokata baseline` reports NOT RUN"))
    out: List[DoctorFinding] = []
    for kind, where, line, effect in lines:
        try:
            win_shell_line(line, root, env)
        except CmdLineRefused as exc:
            out.append(DoctorFinding(
                "warning", "windows-line-refused",
                f"{kind}: {where} is REFUSED on Windows and does not run ({effect}) — {exc}. "
                f"On Windows mokata resolves every program of a cmd line from PATH or refuses the "
                f"line (docs/reference/platform-support.md)"))
    return out


def hook_resolution_findings(surface: Any, home: Any = None, *,
                             windows: Any = None, git_bash: Any = None) -> List[DoctorFinding]:
    """HOOK-RESOLVE — the HARD check that mokata's enforcement plane can actually LAUNCH.

    The failure this exists for: Claude Code silently DROPS a hook whose command does not
    resolve. On a GUI-launched app (minimal PATH, no shell profile) a wired-but-unresolvable
    `mokata-hook` therefore means secret-guard and gate-guard never run — and until this check,
    doctor said nothing at all. A passing doctor and zero enforcement read identically, which
    is the one thing a guardrail must never allow (P14: a gate that silently doesn't run is
    worse than no gate).

    So a dead wired hook is an ERROR, named, carrying the exact command it tried and the one
    remedy that fixes it. Findings are grouped per (surface, program) — four dead hooks on one
    unresolvable command are ONE finding naming four events, not four ways of saying it once.

    Composition only: `hook_wiring.hook_wiring_report` reads the surfaces (settings.json
    project+user, the plugin manifest) with the SAME local resolvability probe
    `mcp_admin.unreachable_registration` uses. NO subprocess is spawned and nothing is written.
    A repo with nothing wired yields NO findings — silence there means "no mokata hooks are
    wired here", which is what it has always meant.

    HOOK-SHELL-AGNOSTIC adds the SECOND question. "Does the command resolve" and "can the shell
    that will run it actually launch it" are different questions, and the old check only asked
    the first — so a hook wired to a perfectly resolvable absolute path was reported healthy
    even where the local shell would parse it as a string and never run it. `windows` /
    `git_bash` default to this machine and are injectable so the Windows verdict is testable
    from a POSIX box."""
    from ..hook_wiring import (SETUP_REMEDY, _git_bash_present, hook_wiring_report,
                               shell_findings)
    if windows is None:
        windows = os.name == "nt"
    if git_bash is None:
        git_bash = _git_bash_present() if windows else True
    try:
        report = hook_wiring_report(getattr(surface, "root", "."), home)
    except (ImportError, OSError, ValueError) as exc:
        report = None
        reason = f"{type(exc).__name__}: {exc}"
    else:
        reason = report.unverifiable
    if reason:
        # D5 — "I could not check" is a finding, never a pass: silence here would read as
        # "the gates are wired and firing", which is precisely what is unknown.
        return [DoctorFinding(
            "error", "hooks-unverifiable",
            f"mokata's hook wiring could NOT be checked ({reason}) — whether the secret-guard / "
            f"gate-guard gates would actually fire is UNVERIFIED. Run `{SETUP_REMEDY}` to rewire "
            f"them to absolute paths")]

    out: List[DoctorFinding] = []
    grouped: dict = {}
    for h in report.dead_hooks:
        # Grouped by the PROGRAM, not the full command: one unresolvable launcher wired to four
        # subcommands is ONE broken thing with one fix, and reporting it four times buries it.
        events, commands = grouped.setdefault((h.surface, h.where, h.program), ([], []))
        events.append(h.event)
        commands.append(h.command)
    for (surface_name, where, program), (events, commands) in grouped.items():
        out.append(DoctorFinding(
            "error", "hooks-not-firing",
            f"{surface_name}: the wired {'/'.join(sorted(set(events)))} hook command does NOT "
            f"resolve — mokata's gates are NOT firing (secret-guard + gate-guard never run, and "
            f"Claude Code drops such a hook silently). Tried: {program!r} "
            f"({len(commands)} hook(s), e.g. {commands[0]!r}, wired in {where}). "
            f"Fix: run `{SETUP_REMEDY}`"))

    # HOOK-SHELL-AGNOSTIC — the per-SHELL question, asked of the hooks that DID resolve (a
    # dead command is already reported above; saying it twice would bury both). HARD, and
    # naming the same single remedy, so a user reads one story across the two stages.
    for level, code, detail in shell_findings(
            [h for h in report.hooks if h.resolves], windows=windows, git_bash=git_bash):
        out.append(DoctorFinding(level, code, detail))

    if windows:
        out.extend(windows_shim_findings(getattr(surface, "root", "."), home,
                                         [h for h in report.hooks if h.resolves]))

    for s in report.dead_servers:
        # A static plugin `mcpServers` entry is spawned DIRECTLY (no shell, one command string,
        # no per-OS branching), so it cannot invoke the self-resolving shim the hooks use —
        # naming it here is the whole remedy this surface can carry. A warning, not an error:
        # every other MCP-reachability report in doctor is informational and does not decide
        # doctor's exit (`mcp_admin.full_status`), and this is the same axis.
        out.append(DoctorFinding(
            "warning", "plugin-mcp-unresolvable",
            f"plugin manifest: the MCP server '{s.name}' is registered as {s.command!r}, which "
            f"does NOT resolve on this PATH — the mokata MCP tools will not start from the "
            f"plugin route ({s.where}). Fix: "
            + (f"install uv (https://docs.astral.sh/uv/ — the plugin starts its server with "
               f"`uvx`, so no `pip install` is needed), or run `{SETUP_REMEDY}` to register an "
               f"installed mokata-mcp at an absolute path; then restart Claude Code"
               if os.path.basename(s.command.split()[0] if s.command else "").lower()
               in ("uvx", "uvx.exe") else
               f"run `{SETUP_REMEDY}` (it registers the server at an absolute path), then "
               f"restart Claude Code")))
    return out


def wiring_drift_findings(surface: Any, home: Any = None) -> List[DoctorFinding]:
    """DOC-ONBOARD — the NAMED diagnostic anchor for stale harness wiring.

    `hook_resolution_findings` above answers "would this wiring launch?". This answers the
    question that outlives an upgrade: "is this wiring the wiring THIS mokata writes?" A user
    who ran `pip install -U mokata` gets the new code and keeps the old settings.json, so a
    hook added — or a matcher widened — since their last `mokata setup claude` is simply absent,
    silently, forever. Nothing errors; the gate just never sees the call it was meant to stop.

    A WARNING, not an error, and the distinction is load-bearing: the wiring that IS here still
    fires. `hooks-not-firing` / `hooks-shell-unrunnable` stay the errors, reserved for gates
    that do not run at all — and the DEAD case is deliberately dropped here rather than reported
    twice in two voices, since `hooks-not-firing` already carries it with the exact command and
    the same one remedy.

    This is the single anchor the other two surfaces derive from: `bootstrap` and the MCP
    `status` tool render `hook_wiring.wiring_drift` through the SAME `wiring_drift_line`, so
    "is the wiring stale" has exactly one answer no matter where you read it."""
    from ..hook_wiring import DRIFT_DEAD, SETUP_REMEDY, wiring_drift
    drift = wiring_drift(getattr(surface, "root", "."), home)
    if not drift.drifted:
        return []
    reasons = [reason for code, reason in drift.items if code != DRIFT_DEAD]
    if not reasons:
        return []
    return [DoctorFinding(
        "warning", "hooks-wiring-stale",
        f"{drift.surface}: mokata's harness wiring is OLDER than the installed mokata — "
        f"{'; '.join(reasons)}. The hooks that are wired still fire; the ones missing or "
        f"mis-matched never see the tool calls they exist to stop. Wired in {drift.where}. "
        f"Fix: run `{SETUP_REMEDY}` (previews the change and asks before writing), then "
        f"restart Claude Code")]


#: `graph_floor_verdict`'s answers. Four, because "the chain already names it", "it is missing and
#: it would ANSWER here", "it is missing and it would answer NOTHING here" and "the question could
#: not be asked" are four different facts about a repo, and a reader that folds the last two into
#: "no finding" cannot tell a healthy chain from an unreadable one (§7g).
FLOOR_WIRED = "wired"
FLOOR_MISSING = "missing"
FLOOR_NOT_APPLICABLE = "not_applicable"
FLOOR_UNDECIDABLE = "undecidable"


def _embedded_floors_for(need: str) -> tuple:
    """The catalog providers for `need` that need NO INSTALL — `kind == "builtin"`.

    ⛔ NOT A LIST OF NAMES, AND THAT IS THE POINT. `ast` is the provider this row is about today,
    but the row is about the CLASS — a chain committed before a floor existed — and the next floor
    to ship would repeat it silently against a typed name.

    ⭐ ONE PROPERTY, ON PURPOSE, AND THE FIRST CUT HAD TWO. It read `DEFAULT_PROFILE`'s chain for
    this capability AND filtered that by `kind`. Both are true and the pair is not gradeable:
    its mutant driver (deleted at 0.0.32 M0) F02 swapped the profile to `full` and came back **GREEN**,
    because `full` adds only non-builtins and the `kind` filter removes them again. **A property
    defended twice is a property no single mutation can break, and therefore one no mutant can
    grade** — the redundancy read as care and functioned as a blind spot. The profile read is gone;
    `kind` is the whole rule and F02 now mutates it.

    ⚠ AND `kind` IS THE RULE THAT MATCHES THE ROW'S OWN JUSTIFICATION — *"the AST floor, which
    needs no install and gives real call/import edges, is sitting right there."* It is also what
    keeps this from NAGGING: without it a user who deliberately unwired `ripgrep` would be told
    their chain is behind, forever, about a choice they made on purpose. **A builtin is not a
    choice — it is the thing that was not on offer yet.**
    """
    from ..profiles import TOOL_CATALOG
    return tuple(t for t, entry in sorted(TOOL_CATALOG.items())
                 if (entry or {}).get("kind") == "builtin"
                 and (entry or {}).get("provides") == need)


def graph_floor_verdict(surface: Any, need: str = "code_graph", detector: Any = None) -> tuple:
    """`(verdict, missing)` — does this repo's `need` chain predate an embedded floor?

    Returns the providers the DEFAULT profile wires, this repo's chain omits, and that would
    actually ANSWER here. ⛔ Reporting one that would answer NOTHING is worse than saying nothing:
    it sends a zero-Python repo to wire a provider whose whole detect strategy is *are there `.py`
    files*, and the user follows the advice and gets the same grep results.
    """
    try:
        m = surface.manifest
        if need not in getattr(m, "capabilities", {}):
            return FLOOR_NOT_APPLICABLE, ()
        chain = list(m.fallback_order(need))
    except Exception:                                 # noqa: BLE001 — see the fail-quiet note
        # An unreadable manifest is NOT "your chain is fine". `diagnose` already reports a broken
        # manifest as an ERROR through `schema.validate_manifest`, so this returns the state that
        # says the question was not asked rather than adding a second voice for the same fault.
        swallowed()
        return FLOOR_UNDECIDABLE, ()

    candidates = tuple(t for t in _embedded_floors_for(need) if t not in chain)
    if not candidates:
        return FLOOR_WIRED, ()

    from ..detect import Detector
    from ..profiles import TOOL_CATALOG
    # ⚠ THE DETECTOR IS ROOTED AT THE SURFACE, NOT AT THE CWD, and it is the difference between
    # a real answer and a coincidence. `python_files` — the AST floor's whole detect strategy — is
    # the one root-dependent probe in the catalog, and a doctor run from a parent directory would
    # otherwise report on whatever Python happened to be under the shell's cwd rather than under
    # the repo being diagnosed. `Detector` takes the root for exactly this reason (GR.S2).
    det = detector if detector is not None else Detector(root=getattr(surface, "root", "."))
    answering = []
    for tid in candidates:
        try:
            if det.is_present(tid, TOOL_CATALOG[tid]):
                answering.append(tid)
        except Exception:                             # noqa: BLE001 — see below
            # ⛔ A FAILED PROBE IS `UNDECIDABLE`, NOT "NOTHING TO REPORT". Skipping the candidate
            # would make an unaskable question byte-identical to an answered one — the finding
            # simply would not appear, and the user would read a clean doctor run as *your chain
            # is fine*. `diagnose` already takes this posture for the rule tiers
            # (`rules-unverifiable`: *"Could not check" is a finding*), and this follows it.
            # Broad because `is_present` spans every detect strategy in the catalog: a filesystem
            # walk, a PATH lookup and an importlib probe, whose failure classes have nothing in
            # common and none of which may crash a read-only diagnostic.
            swallowed()
            return FLOOR_UNDECIDABLE, candidates
    if not answering:
        return FLOOR_NOT_APPLICABLE, candidates
    return FLOOR_MISSING, tuple(answering)


#: `ts_parser_verdict`'s answers. Four, because "there is no TypeScript here", "there is and the
#: parser is in", "there is and it is NOT" and "the question could not be asked" are four different
#: facts about a repo (§7g).
TS_NOT_APPLICABLE = "ts_not_applicable"
TS_PARSED = "ts_parsed"
TS_UNPARSED = "ts_unparsed"
TS_UNDECIDABLE = "ts_undecidable"

#: How many files a repo must carry before this check calls it "a TypeScript repo". ⚠ ONE is
#: deliberate and it is the low end on purpose: a single `.ts` file whose symbols are missing from
#: the graph is still a wrong answer, and a threshold picked to avoid seeming noisy would be a
#: threshold that hides the smallest instance of the defect. What keeps this quiet is that it fires
#: only when the parser is ABSENT — a repo with the extra installed never sees it.
TS_MINIMUM_FILES = 1


def ts_parser_verdict(root: str, available=None, walker=None) -> tuple:
    """`(verdict, count)` — does this repo hold TypeScript the graph cannot currently read?

    ⭐ G14 CLAUSE 3, AND THE RULING SAYS THIS IS WHAT MAKES THE RULING ACCEPTABLE. `[graph-ts]` is
    an optional extra, so the DEFAULT experience on a TypeScript repo is the degraded one — and
    `JS-TS-GRAPH-FLOOR`'s second complaint is that *"the refusal arrives last rather than first"*:
    a user completes six phases and is refused at emit. **An extra that announces itself at the
    first structural question is a choice; an extra nobody hears about until phase seven is the
    defect the row filed.** doc 105 §9: *"If clause 3 is not built, re-open G14."*

    ⛔ COUNTS THE REPO'S OWN FILES, using the SAME corpus predicate the walker uses, so the check
    and the thing it describes cannot disagree — and the same `prune_source_dirs` walk, so a repo
    whose only TypeScript is inside `node_modules` is NOT a TypeScript repo for this purpose.
    """
    from ..knowledge import ts_edges
    from ..repo_walk import prune_source_dirs
    is_source = walker if walker is not None else ts_edges.is_ts_source
    try:
        count = 0
        for dirpath, dirnames, filenames in os.walk(root):
            prune_source_dirs(dirpath, dirnames)
            for name in filenames:
                if is_source(name):
                    count += 1
    except Exception:                                 # noqa: BLE001 — see below
        # ⛔ An unwalkable tree is UNDECIDABLE, not "no TypeScript here". Reporting the absence of
        # something you could not look for is the collapse this module refuses everywhere else.
        swallowed()
        return TS_UNDECIDABLE, 0
    if count < TS_MINIMUM_FILES:
        return TS_NOT_APPLICABLE, count
    have = ts_edges.available if available is None else available
    try:
        installed = bool(have())
    except Exception:                                 # noqa: BLE001 — a probe is not a verdict
        swallowed()
        return TS_UNDECIDABLE, count
    return (TS_PARSED if installed else TS_UNPARSED), count


def crg_resolution_findings(resolve=None) -> List[DoctorFinding]:
    """0.0.26 O15 `CRG-RESOLUTION-HERMETIC` — which code-review-graph mokata runs, said when it
    matters: an in-env copy REFUSED (version outside the grounded range / no metadata), or a copy
    on PATH from ANOTHER environment that mokata deliberately does not use. Silent when neither
    (a core install with no code-review-graph anywhere is not a finding)."""
    if resolve is None:
        from ..crg_resolve import resolve_crg as resolve
    res = resolve()
    if res.disabled:
        return []                       # switched off on purpose; `graph status` names the floor
    if res.refused:
        return [DoctorFinding("warning", "code-review-graph-refused", res.describe())]
    if res.outside:
        if res.ok:
            return [DoctorFinding(
                "info", "code-review-graph-outside-env",
                f"mokata runs {res.describe()}; the code-review-graph on PATH ({res.outside}) "
                f"belongs to another environment and is NOT used.")]
        return [DoctorFinding("warning", "code-review-graph-outside-env", res.describe())]
    return []


def ts_parser_findings(surface: Any, available=None) -> List[DoctorFinding]:
    """`JS-TS-GRAPH-FLOOR` clause 3 — say it here, not at emit."""
    root = getattr(surface, "root", ".")
    verdict, count = ts_parser_verdict(root, available=available)
    if verdict == TS_UNDECIDABLE:
        return [DoctorFinding(
            "info", "graph-ts-unverifiable",
            "whether this repo holds TypeScript the code graph cannot read could NOT be "
            "determined — the tree or the parser probe was unreadable. This check ran and "
            "answered nothing; it is not a pass.")]
    if verdict != TS_UNPARSED:
        return []
    return [DoctorFinding(
        "warning", "graph-ts-absent",
        "this repo holds %d TypeScript file(s) and mokata cannot read them: the code graph is "
        "answering from the lexical floor for all of them, so `implementers`, `callers` and "
        "blast radius are incomplete HERE even when they look fine. Nothing is wrong with your "
        "setup — the parser ships as an opt-in extra so a base install adds no dependency for "
        "the majority who never open a .ts file (`mokata[full]` includes it). Fix: run `%s`, then "
        "`mokata index`. No configuration and no flag: with it present the files are simply in "
        "the graph." % (count, _graph_ts_install_line()))]


def _graph_ts_install_line() -> str:
    """0.0.26 L1 (`FULL-MODE-OMITS-GRAPH-TS`): the fix line for THIS installer, quoted for THIS
    platform's shells — `pip install 'mokata[graph-ts]'` is wrong in a uv tool env and fails as
    printed in cmd.exe."""
    from .. import fixes
    return fixes.fix_for("ts", "not-installed").command


_PYTHON_PROJECT_FILES = ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "Pipfile")


def project_python_findings(surface: Any, environ: Any = None) -> List[DoctorFinding]:
    """0.0.23 B2 — name the Python the project's tests run in (`VENV-TEST-INTERPRETER`).

    Only on a Python project (a packaging/requirements file at the root): every other repo gets no
    line, so doctor's output is unchanged there. An `info`, never a warning — finding no env is a
    fact to state, not a fault: the tests then run on system Python, and doctor says so."""
    from .. import project_env
    root = getattr(surface, "root", ".")
    if not any(os.path.exists(os.path.join(root, f)) for f in _PYTHON_PROJECT_FILES):
        return []
    env = project_env.resolve(root, project_env.settings_python(getattr(surface, "manifest", None)),
                              environ, ask_tools=False)
    return [DoctorFinding("info", "project-python",
                          "Project Python: %s — `mokata baseline` and the TDD gates run the "
                          "project's tests there, whether or not a venv is activated. Override "
                          "with `settings.python`." % project_env.describe(env))]


def install_isolation_findings(surface: Any, **kw) -> List[DoctorFinding]:
    """0.0.23 B4 — `INSTALL-ISOLATED-BY-DEFAULT`: warn when mokata is installed inside this repo's
    own environment, or when PATH's `mokata` is a different-version install shadowing this one.
    Silent when healthy; never raises (see :mod:`mokata.install_isolation`)."""
    from .. import install_isolation
    root = getattr(surface, "root", ".")
    return [DoctorFinding("warning", code, text)
            for code, text in install_isolation.warnings(str(root), **kw)]


def graph_floor_findings(surface: Any, need: str = "code_graph",
                         detector: Any = None) -> List[DoctorFinding]:
    """`WIRED-GRAPH-CHAIN-PREDATES-THE-AST-PROVIDER` — doctor NOTICES, and PROPOSES.

    A `code_graph` chain committed before the embedded AST provider shipped names external tools
    and the grep floor, and **nothing re-offers the AST provider to a repo whose manifest was
    written earlier.** A user whose chain read `['neo4j', 'ripgrep', 'grep']` lost Neo4j at 0.0.18
    and landed on **grep**, while the AST floor — no install, real call/import edges — sat right
    there unwired.

    ⭐ THE REMOVAL NOTICE CAN SAY *"the canonical graph already answers here"* AND BE TRUE ABOUT THE
    PRODUCT AND FALSE ABOUT THAT REPO. That gap — between a correct message and a correct outcome —
    is the whole row.

    ⛔ A WARNING THAT PROPOSES, NEVER A WRITE. The row was deliberately left unfixed at 0.0.18
    stage 14 because *"re-writing a user's committed chain is a governed write and a removal stage
    is the wrong place to introduce one (P2)"*. Doctor is read-only; it names the one command that
    makes the change through the ordinary human gate, and `mokata reconfigure --add` previews the
    diff and asks before writing.

    ⚠ THE REMEDY IS VERIFIED BY EXECUTION, not by being spelled correctly — the lesson stage 11b
    paid for. `mokata reconfigure --add ast` against a chain of `['ripgrep', 'grep']` produces
    `['ast', 'ripgrep', 'grep']`, front of the chain, and `test_a18_*` runs exactly that.
    """
    verdict, missing = graph_floor_verdict(surface, need, detector)
    if verdict == FLOOR_UNDECIDABLE:
        # INFO, not warning: nothing is known to be wrong. But a check that could not run must not
        # look like a check that passed (§7f — a clean result can mean UNGRADABLE).
        return [DoctorFinding(
            "info", "graph-floor-unverifiable",
            "whether capability '%s' is wired to an embedded floor could NOT be determined — the "
            "manifest or the provider probe was unreadable, so this check ran and answered "
            "nothing. It is not a pass." % (need,))]
    if verdict != FLOOR_MISSING:
        return []
    names = ", ".join("`%s`" % t for t in missing)
    return [DoctorFinding(
        "warning", "graph-floor-unwired",
        "capability '%s' is wired to a chain that PREDATES %s — a provider mokata now wires by "
        "default, that needs no install, and that answers on this repo. Your chain still "
        "resolves; it resolves to a weaker provider than the one sitting here unused. This is "
        "usually a manifest written before that floor shipped, not a choice. "
        "Fix: run `mokata reconfigure --add %s` (previews the change and asks before writing) — "
        "mokata will not edit a chain you committed without being asked."
        % (need, names, " ".join(missing)))]


def wiring_check_lines(root: str = ".", home: Any = None, *,
                       ascii_only: bool = False) -> tuple:
    """`mokata doctor --wiring` — the WIRING-ONLY check, as `(ok, lines)`.

    Deliberately free of a `Surface`: this is what a user runs right after an upgrade (the
    plugin route's `mokata update` follow-up), and what a user runs when the wiring is the thing that is broken. Requiring an
    initialized `.mokata/` there would make the diagnostic unavailable in exactly the situations
    it exists for. Composes the two existing checks — nothing here re-derives a verdict.

    `ok` answers exactly the question asked — "is my wiring launchable AND current" — which
    makes it both stricter and narrower than the full `mokata doctor`:

      * STRICTER: stale wiring is a warning there (what is wired still fires, so it must not
        flip a general health check's exit) but decides the verdict HERE, because "yes, apart
        from the part that is out of date" is not an answer to the question.
      * NARROWER: `plugin-mcp-unresolvable` is reported and does NOT decide it. That warning is
        about the MCP *server* on the plugin route — a different axis, informational everywhere
        else in doctor — and letting it fail this check would announce a problem immediately after
        a re-wire that worked perfectly."""
    shim = SimpleNamespace(root=str(root))
    findings = (hook_resolution_findings(shim, home) + wiring_drift_findings(shim, home))
    glyph_ok = "[ok]" if ascii_only else "✓"
    glyph_bad = "[!]" if ascii_only else "⚠"
    if not findings:
        from ..hook_wiring import wiring_drift
        if not wiring_drift(str(root), home).checked:
            return True, [f"{glyph_ok} hooks: nothing wired in this repo's settings.json — "
                          f"run `mokata setup claude` to wire mokata's gates."]
        return True, [f"{glyph_ok} hooks: wired, launchable, and current."]
    deciding = [f for f in findings
                if f.severity == "error" or f.code == "hooks-wiring-stale"]
    lines = [f"{glyph_bad} hooks: {len(findings)} problem(s) found."]
    lines.extend(f"  [{f.severity}] {f.code}: {f.detail}" for f in findings)
    return not deciding, lines


def render_degrade_report(*, ascii_only: bool = False) -> str:
    """D5 — WHAT SILENTLY DEGRADED THIS SESSION. The one place that question has an answer.

    Before D5 it had none: a degrade notice printed ONCE into a scrollback and was gone, so the
    user who scrolled past it — or who was never looking at the terminal, because the notice fired
    inside a hook — had no way to ask again. `degrade.emitted_notices()` remembers them; this
    renders them (P16: a degrade you can't see is a lie in the proof. P17: recovery starts with
    knowing something broke).

    IMPORTANT — what this can and cannot say. It reports the notices emitted IN THIS PROCESS. Most
    of mokata's degrades happen in the process the user is watching (a CLI command, an MCP tool
    call), so the honest phrasing is "this session", and the block says so rather than implying a
    durable, cross-process degrade history it does not have. A hook is a SEPARATE short-lived
    process: its notice went to the hook's stderr and is not in this registry. That is a real
    limitation, stated here rather than papered over — the durable cross-process record would be a
    ledger row, which D5 deliberately did not add (no new failure semantics).

    Empty is the common case, and it prints NOTHING: a doctor run on a healthy repo must not grow
    a permanent "0 degrades" line that trains the user to skip the section that matters."""
    from ..degrade import emitted_notices
    notices = emitted_notices()
    if not notices:
        return ""
    glyph = "[!]" if ascii_only else "⚠"
    lines = [f"{glyph} degraded this session ({len(notices)}) — a capability fell back to a floor:"]
    for notice in notices:
        lines.append(f"  {notice.render(ascii_only=ascii_only)}")
    lines.extend(_repeat_lines())
    return "\n".join(lines)


def _repeat_lines() -> List[str]:
    """HOW MANY TIMES each checkpoint failed — not how many times it was ANNOUNCED.

    ⛔ THE NOTICE IS ONCE PER MOMENT AND THE FAILURE IS NOT, and until 0.0.20 those two were the
    same number on every surface mokata has. OSS #68 reports *"session_save was degrading all
    session"*: one line early, silence after, and a session in which the checkpoint failed a hundred
    times renders byte-identically to one in which it failed once and recovered — doc 85 §7g, in the
    report that exists to answer *"what degraded?"*. Suppressing the repeat NOTICE is right; a
    reader who then asks doctor is asking precisely for the number, and it costs one line.

    Only repeats are listed: a single failure is already fully described by its notice above, and a
    permanent `x1` on every row is the "0 degrades" noise this block's own docstring refuses."""
    from ..session_flow import persist_failures
    repeats = {moment: n for moment, n in persist_failures().items() if n > 1}
    if not repeats:
        return []
    out = ["  and it kept failing after the one notice above:"]
    for moment, n in sorted(repeats.items()):
        out.append(f"    checkpoint '{moment}' failed {n} times this session")
    return out


def _port_listening(port: int) -> bool:
    import socket
    if not port:
        return False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def http_gate_findings(surface: Any, *, listening: Any = None,
                       version: Any = None) -> List[DoctorFinding]:
    """U8 — `mokata setup claude --http-gates` wired a PreToolUse http hook with `onFailure: "block"`
    to the local IDE server. Silent when it is not wired. `listening` / `version` are the test seams
    for "is the server up" and "which Claude Code is installed"."""
    from pathlib import Path
    from ..harness_setup import HTTP_GATES_MIN_CLAUDE_CODE, LOCAL_SETTINGS, http_gates_wired
    local = Path(surface.root) / ".claude" / LOCAL_SETTINGS
    if not http_gates_wired(local):
        return []
    from ..claude_code_version import fmt, installed_version
    from ..errors import RecordRefused
    from ..ide.bus import read_bridge
    try:
        rec = read_bridge(surface.root) or {}
    # D9 (0.0.29): a refused record is a line, never a traceback. NARROW (H-a merge): `read_bridge`
    # returns None for an absent or unparseable record and raises only `RecordRefused`; any other
    # error here is a real one and must not be swallowed as "refused".
    except RecordRefused as exc:
        return [DoctorFinding("warning", "ide-bridge-record-refused", f"IDE bridge record: {exc}")]
    try:
        port = int(rec.get("port") or 0)
    except (TypeError, ValueError):
        port = 0
    up = (listening or _port_listening)(port)
    out = [DoctorFinding(
        "info", "http-gates-on",
        f"FAIL-CLOSED http gate hooks are wired in {local}: while the mokata IDE server is not "
        "running, Claude Code BLOCKS every gated tool call. The `mokata-hook` command gates still "
        "run. Turn it off by re-running `mokata setup claude` without `--http-gates`.")]
    if not up:
        out.append(DoctorFinding(
            "error", "http-gates-server-down",
            f"the mokata IDE server is NOT running (port {port or 'unknown'}), so Claude Code is "
            "refusing every gated tool call in this repo right now. Start it with "
            "`mokata ide --foreground`, or remove the flag with `mokata setup claude`."))
    v = version if version is not None else installed_version()
    if v is not None and tuple(v) < HTTP_GATES_MIN_CLAUDE_CODE:
        out.append(DoctorFinding(
            "warning", "http-gates-claude-code-too-old",
            f"Claude Code {fmt(tuple(v))} predates `onFailure: \"block\"` "
            f"({fmt(HTTP_GATES_MIN_CLAUDE_CODE)}): an unreachable http gate is a NON-blocking "
            "error there, so the http lane fails OPEN (the command gates still run). Update Claude "
            "Code (`claude update`)."))
    return out


def ide_bridge_version_findings(surface: Any, *, version: Any = None) -> List[DoctorFinding]:
    """CC-COMPAT — `--ide-bridge` wired a hook shape (http on POSIX, exec-form `args` on Windows)
    that this Claude Code predates: name the surface and what is lost. Silent when nothing is wired,
    Claude Code is absent, or it is new enough. `version` is the test seam."""
    from pathlib import Path
    from ..claude_code_version import MANIFEST, fmt, installed_version, parse
    from ..harness_setup import LOCAL_SETTINGS
    from ..harness_bridge import ide_bridge_surfaces
    used = ide_bridge_surfaces(Path(surface.root) / ".claude" / LOCAL_SETTINGS)
    if not used:
        return []
    v = version if version is not None else installed_version()
    if v is None:
        return []
    rows = {s["id"]: s for s in MANIFEST["surfaces"]}
    out = []
    for sid in used:
        need = parse(rows[sid]["since"])
        if need and tuple(v) < need:
            out.append(DoctorFinding(
                "warning", "ide-bridge-claude-code-too-old",
                f"Claude Code {fmt(tuple(v))} predates {sid} ({fmt(need)}), which "
                f"`mokata setup claude --ide-bridge` wired: {rows[sid]['loss']}. Update Claude "
                "Code (`claude update`)."))
    return out


def unused_settings_findings(surface: Any) -> List[DoctorFinding]:
    """0.0.29 lane G (G-Q1) — a setting mokata no longer reads, left in the manifest. Named so it is
    not mistaken for a knob that works; changes nothing (pre-1.0: no shim). Never raises."""
    try:
        mcp = surface.manifest.setting("mcp", {})
        flat = surface.manifest.setting("mcp.test_timeout_seconds")
    except Exception:  # noqa: BLE001 — informational; a bad manifest is reported elsewhere
        swallowed()
        return []
    if flat is None and not (isinstance(mcp, dict) and "test_timeout_seconds" in mcp):
        return []
    return [DoctorFinding(
        "info", "setting-no-longer-read",
        "`settings.mcp.test_timeout_seconds` is no longer read (baseline has no wall clock since "
        "0.0.29; `settings.baseline.silence_seconds` is the knob) — delete it from "
        "`.mokata/manifest.json`")]


def login_override_findings(environ: Any = None) -> List[DoctorFinding]:
    """NO-API-KEY-GUARD (runtime) — a billing credential in the environment outranks the user's
    Claude login in Claude Code. mokata needs none; say so, naming the variable (never its value)."""
    from ..billing_env import login_overrides, notice
    names = login_overrides(environ)
    return [DoctorFinding("warning", "claude-billing-env", notice(names))] if names else []


def session_worktree_findings(surface: Any) -> List[DoctorFinding]:
    """P31 — the session worktree policy, always stated (it decides where every session may edit):
    `always` (default) / `off` / `always` degraded to off (no git). A bad value is a warning."""
    from ..session_worktrees import CONFIG_KEY, effective_policy
    pol = effective_policy(surface.root)
    out: List[DoctorFinding] = []
    if pol.problem:
        out.append(DoctorFinding("warning", "session-worktree-setting", pol.problem))
    if pol.always:
        detail = (f"{CONFIG_KEY} = always — every Claude Code session works in its own git worktree "
                  f"(.claude/worktrees/<name>/, branched from HEAD); edits in the main checkout are "
                  f"refused until the session enters one. Merge back from the IDE's Worktrees panel.")
    elif pol.reason:
        detail = f"{CONFIG_KEY} = {pol.configured}, but OFF here: {pol.reason}"
    else:
        detail = (f"{CONFIG_KEY} = off — sessions share the main checkout; Bash changes are "
                  f"attributed by call window (shared when two sessions overlap)")
    out.append(DoctorFinding("info", "session-worktrees", detail))
    return out


def background_job_findings(surface: Any) -> List[DoctorFinding]:
    """0.0.26 P37 — each job the IDE handed over (or cancelled) when it last closed, newest first:
    still running, done, failed or cancelled, and when. A failure is a WARNING with the worker's
    own message; the rest are information. Nothing is listed when nothing was handed over."""
    import time as _time
    try:
        from ..ide.handoff import snapshots
        jobs = snapshots(surface.root)
    except (OSError, ValueError, ImportError) as exc:
        return [DoctorFinding("warning", "background-jobs",
                              f"could not read the IDE's background-job records ({exc})")]
    out = []
    for j in jobs:
        when = j.get("finished")
        at = _time.strftime("%Y-%m-%d %H:%M", _time.localtime(float(when))) if when else ""
        label = j.get("label") or j.get("kind")
        if j["state"] == "running":
            out.append(DoctorFinding("info", "background-job",
                                     f"{label}: still running after the IDE closed — {j['note']}"))
        elif j["state"] == "failed":
            out.append(DoctorFinding("warning", "background-job-failed",
                                     f"{label}: failed after the IDE closed{' at ' + at if at else ''}"
                                     f" — {j.get('error') or 'no reason recorded'}"))
        else:
            word = "finished" if j["state"] == "done" else j["state"]
            msg = j.get("note") or ""
            out.append(DoctorFinding("info", "background-job",
                                     f"{label}: {word} after the IDE closed"
                                     f"{' at ' + at if at else ''}{' — ' + msg if msg else ''}"))
    return out


#: The most run specs `unsealed_spec_findings` reads (one small JSON read each).
UNSEALED_SCAN_CAP = 200


def unsealed_spec_findings(surface: Any) -> List[DoctorFinding]:
    """R2/L7b (0.0.26) — runs whose spec mokata now REFUSES to build against. A spec approved by
    0.0.25 has no `tasks[]` and no plan hash, so its run's next implementation write is blocked
    ("re-emit it with tasks[]"); a spec edited after approval is blocked as a changed plan. Name each
    run and the EXACT command that re-approves it: `spec emit` before any test is RED, `spec amend`
    once one is (a re-emit is refused then). Read-only, bounded, never raises."""
    import os as _os
    from ..plan_tasks import ATTEST_MISMATCH, attest
    from ..state import StateStore
    from ..tdd_state import load as load_tdd, state_dir
    try:
        sdir = state_dir(surface.root)
        names = sorted(n for n in _os.listdir(sdir)
                       if n.startswith("emitted_spec__") and n.endswith(".json"))
    except (OSError, AttributeError):
        return []
    store = StateStore(sdir)
    out: List[DoctorFinding] = []
    for name in names[:UNSEALED_SCAN_CAP]:
        key = name[:-len(".json")]
        run = key[len("emitted_spec__"):]
        try:
            data = store.read(key)
        except OSError:
            continue
        if not isinstance(data, dict):
            continue
        att = attest(data)
        if att.ok:
            continue
        try:
            red, _green = load_tdd(store, run)
        except (OSError, TypeError, ValueError):
            red = set()
        if att.code != ATTEST_MISMATCH:
            out.append(DoctorFinding(
                "warning", "spec-needs-reapproval",
                f"run {run}: its spec was approved before 0.0.26 (no tasks[], no plan hash), so "
                f"implementation writes for it are BLOCKED where the run-state gates are enforced (a live run in Claude Code with the hooks wired). Re-approve it with one command — it "
                f"proposes a one-task plan over the spec's criteria and scope, you approve it: "
                f"mokata spec migrate {run}"))
            continue
        pin = f"MOKATA_SESSION_ID={run}"
        cmd = (f"{pin} mokata spec amend --file spec.json --reason \"re-approve the plan\""
               if red else f"{pin} mokata spec emit --file spec.json")
        out.append(DoctorFinding(
            "warning", "spec-needs-reapproval",
            f"run {run}: its plan CHANGED after approval, so implementation writes for it are "
            f"BLOCKED. Re-approve the plan you mean (`mokata spec show` prints it): {cmd}"))
    if len(names) > UNSEALED_SCAN_CAP:
        out.append(DoctorFinding("info", "spec-needs-reapproval",
                                 f"only the first {UNSEALED_SCAN_CAP} of {len(names)} run specs "
                                 f"were checked"))
    return out


def state_door_dirs(root: str, user_home: Optional[str] = None) -> List[str]:
    """0.0.30 C (ST-8) — every directory a state-door file lives in for `root`: the run-state store,
    the flush-liveness file's directory, the session index, the publish marks, and the user's
    `~/.mokata` (the reset tombstone). One `listdir` each; a directory that does not exist costs a
    failed `listdir` and is skipped."""
    import os
    dirs: List[str] = []
    try:
        from ..tdd_state import state_dir
        sd = state_dir(root)
        dirs += [sd, os.path.dirname(sd)]        # the store, and temp_local/ (flush liveness)
    except Exception:  # noqa: BLE001 — a root the resolver cannot place has no store to list
        swallowed()
        pass
    for probe in ("session_index", "team_events"):
        try:
            if probe == "session_index":
                from ..session_index import index_dir
                dirs.append(index_dir(root))
            else:
                from ..team_events import publish_marks_path
                dirs.append(os.path.dirname(publish_marks_path(root)))
        except Exception:  # noqa: BLE001 — an optional surface; nothing to list for it
            swallowed()
            pass
    dirs.append(os.path.join(user_home or os.path.expanduser("~"), ".mokata"))
    seen, out = set(), []
    for d in dirs:
        key = os.path.normcase(os.path.abspath(d))
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def state_unreadable_rows(dirs: List[str]) -> List[dict]:
    """Every refused key (re-checked: a hand-restored file is no longer reported) and every aside,
    across `dirs` — one `listdir` per directory (`state.unreadable_listing`)."""
    from ..state import unreadable_listing
    rows: List[dict] = []
    for d in dirs:
        rows.extend(unreadable_listing(d))
    return rows


def state_door_findings(dirs: List[str]) -> List[DoctorFinding]:
    """Doctor's lines for the state door: a REFUSED key is an error (an operation on it stops until
    it is restored or moved aside — `mokata doctor --fix`); an ASIDE is info (the bytes mokata kept
    when it started that file fresh; delete it yourself once you no longer want it). Path + fixed
    code only — never the file's content."""
    out: List[DoctorFinding] = []
    for r in state_unreadable_rows(dirs):
        if r["kind"] == "refused":
            out.append(DoctorFinding(
                "error", "state-refused",
                f"{r['path']} cannot be read ({r['code']}); mokata did not change it and refuses "
                f"every update of it. Restore it, or run `mokata doctor --fix` to move it aside "
                f"(nothing is deleted)."))
        else:
            out.append(DoctorFinding(
                "info", "state-moved-aside",
                f"{r['path']} holds the bytes of a state file mokata could not read and started "
                f"fresh; nothing was deleted (remove it yourself when you no longer need it)."))
    return out


def state_fix_steps(dirs: List[str]) -> List[dict]:
    """What `mokata doctor --fix` would do for the state door: move each REFUSED file aside. Read-only."""
    return [{"path": r["path"], "code": r["code"], "key": r["key"]}
            for r in state_unreadable_rows(dirs) if r["kind"] == "refused"]


def apply_state_fix(steps: List[dict]) -> List[str]:
    """Apply approved state-door steps (the human gate is the caller's — `cmd_fix`'s terminal yes):
    each refused file is moved aside through `state.set_aside` (its lock, link/no-replace; nothing is
    deleted). Returns the asides made; a file that could not be moved raises `OSError` unchanged."""
    from ..state import set_aside
    return [set_aside(s["path"]) for s in steps]


def diagnose(surface: Any) -> DoctorReport:
    findings: List[DoctorFinding] = []
    m = surface.manifest

    # 1) manifest schema validity
    for e in schema.validate_manifest(m.data):
        findings.append(DoctorFinding("error", "manifest", e))

    # 1b) 0.0.22 E1 — the Claude Code floor. SILENT when Claude Code is absent (another harness is
    # not an old Claude Code) or new enough; a WARNING naming each feature that is off when older.
    from ..claude_code_version import check as claude_code_check
    cc = claude_code_check()
    if not cc.ok:
        findings.append(DoctorFinding("warning", "claude-code-too-old", cc.detail()))

    # 2) missing providers — capabilities that resolve to nothing present
    for need in m.capabilities:
        try:
            res = surface.router.resolve(need)
        except ManifestError as exc:
            findings.append(DoctorFinding("error", "bad-capability", str(exc)))
            continue
        if not res.available:
            tried = ", ".join(t for t, _ in res.attempted) or "none"
            findings.append(DoctorFinding(
                "error", "missing-provider",
                f"capability '{need}' has no present provider (tried: {tried})"))

    # 3) broken adapters — each tool must satisfy the adapter contract
    for tid, tool in m.tools.items():
        errs = validate_adapter({"name": tid, "provides": [tool.get("provides")],
                                 "kind": tool.get("kind"), "detect": tool.get("detect")})
        for e in errs:
            findings.append(DoctorFinding("error", "broken-adapter", f"{tid}: {e}"))

    # 4) role conflicts — >1 provider for one capability (resolved by precedence)
    for need, providers in overlapping_capabilities(m).items():
        findings.append(DoctorFinding(
            "warning", "role-conflict",
            f"capability '{need}' claimed by {providers} (resolved by precedence)"))

    # 5) config — rule caps + trust levels
    try:
        for e in validate_caps(load_rules(surface)):
            findings.append(DoctorFinding("error", "rules-cap", e))
    except (OSError, ImportError, AttributeError) as exc:
        # D5 — the rule TIERS could not be loaded, so their caps were never checked. Silently
        # skipping the check reads, from doctor's output, exactly like passing it: the user is told
        # nothing and infers the rules are within budget. "Could not check" is a finding.
        findings.append(DoctorFinding(
            "error", "rules-unverifiable",
            f"the rule tiers could NOT be loaded ({type(exc).__name__}) — their line caps were "
            f"NOT validated, so an over-cap tier would be invisible here. The rules injected into "
            f"your session are UNVERIFIED"))
    configured_trust = (m.setting(TRUST_SETTINGS_KEY, {}) or {})
    for tool, level in configured_trust.items():
        if level not in TRUST_LEVELS:
            findings.append(DoctorFinding(
                "error", "bad-trust",
                f"tool '{tool}' has invalid trust level '{level}'"))
    # SI.4 — the SURFACE TRUTH (P22). A dial the user has set must not imply teeth it does not have:
    # on MCP, SI.3 already forces every write through propose → a human mints → redeem, so
    # `propose-only` and `gated-write` land on identical behaviour there. Say so, rather than let the
    # three-rung name imply a three-rung ladder.
    if configured_trust:
        findings.append(DoctorFinding(
            "info", "trust-surfaces",
            "trust is enforced on the mcp write surface (per-tool level, else the `mcp` surface "
            "default, else gated-write). What the levels do there is on the trust page "
            "(docs/security.md). CLI writes carry their tool identity but are not yet governed "
            "by the dial."))

    # 6b) R11 — token-estimate calibration drift (a logged actual that blew the chars/4 margin).
    findings.extend(calibration_drift_findings(surface))
    # H-2 — the aggregate beside the per-window warning: the constant, measured, whether or not
    # it is in trouble. See `token_calibration_findings` for why the two are not one.
    findings.extend(token_calibration_findings(surface))

    # 6b-ii) MS.S3 — audit ledger hash-chain integrity (a broken/tampered/truncated trust record).
    findings.extend(ledger_integrity_findings(surface))

    # 6b-ii-b) 0.0.30 C (ST-8) — state files the state door REFUSED (until resolved) or MOVED ASIDE.
    findings.extend(state_door_findings(state_door_dirs(getattr(surface, "root", "."))))

    # 6b-iii) HOOK-RESOLVE — are the WIRED gate hooks actually launchable? A hook whose command
    # does not resolve is dropped SILENTLY by Claude Code, so "wired" has never implied "firing".
    # This is the only place that difference is visible.
    findings.extend(hook_resolution_findings(surface))

    # 0.0.29 ruling D16 — a statusLine / baseline line the Windows cmd guard refuses is reported
    # with the line, the reason and the fix (never silent).
    from ..baseline import baseline_command
    findings.extend(windows_command_line_findings(getattr(surface, "root", "."), None,
                                                  baseline_command(m)))

    # 0.0.26 P31 — where sessions may edit: the session worktree policy, always stated.
    findings.extend(session_worktree_findings(surface))

    # 0.0.26 P37 — work a closing IDE handed to a background worker (or cancelled): how it ended.
    findings.extend(background_job_findings(surface))
    # 0.0.26 R2/L7b — runs whose spec predates the task plan (or changed after approval): blocked
    # until re-approved, with the exact command.
    findings.extend(unsealed_spec_findings(surface))

    # 0.0.23 B2 — which Python the project's own tests run in (Python projects only).
    findings.extend(project_python_findings(surface))

    # 0.0.23 B4 — is mokata itself installed where it should be (isolated, not shadowed)?
    findings.extend(install_isolation_findings(surface))

    # 6b-iii-b) DOC-ONBOARD — is that wiring the wiring THIS mokata writes? A pip upgrade leaves
    # settings.json exactly as the previous version wrote it, so a hook added (or a matcher
    # widened) since the user's last `mokata setup claude` is silently absent. Warning-level:
    # what IS wired still fires. Same verdict the briefing and the MCP status surface render.
    findings.extend(wiring_drift_findings(surface))

    # 6b-iii-c) WIRED-GRAPH-CHAIN-PREDATES-THE-AST-PROVIDER — a capability chain committed before
    # an embedded floor shipped goes on resolving, quietly, to a weaker provider than the one
    # sitting here unused. Nothing else re-offers it: `init` writes a chain once and `--add` is
    # something a user has to know to run. Warning-level and PROPOSING, never writing — the chain
    # is a file the user owns (P2), so doctor names the command and the human gate does the rest.
    findings.extend(graph_floor_findings(surface))

    # 6b-iii-c2) 0.0.26 O15 — which code-review-graph mokata runs (its own env only), and any copy
    # on PATH from another environment it refuses to adopt silently.
    findings.extend(crg_resolution_findings())

    # 6b-iii-d) JS-TS-GRAPH-FLOOR clause 3 (doc 105 §9/G14) — a repo whose TypeScript the graph
    # cannot read hears about it HERE, at the first structural question, rather than at emit six
    # phases later. The ruling that made `[graph-ts]` an extra says in terms that this clause is
    # what makes that ruling acceptable.
    findings.extend(ts_parser_findings(surface))

    # 6b-iv) SECRET-IGNORE — the active suppression count (and a tampered store as an error), so
    # entropy-layer ignores stay VISIBLE rather than accumulating unseen.
    findings.extend(secret_ignore_findings(surface))

    # 6b-v) WT.S3 FR-WT-6 (0.0.23 E3) — worktree state: vanished (prunable), merged-but-still-
    # present and session-exited worktrees, each with the command that tidies it. Warning/info
    # only (never fails doctor); silent for a non-git repo or a healthy set; never raises.
    from ..worktree_manage import worktree_findings
    findings.extend(worktree_findings(surface))

    # 6b-u8) 0.0.25 Lane HB — the opt-in FAIL-CLOSED http gate hooks: while they are wired, say so,
    # and say it LOUDLY when the IDE server they need is down (Claude Code is refusing every gated
    # tool call) or Claude Code is too old to honour `onFailure: "block"`.
    findings.extend(http_gate_findings(surface))
    # 6b-cc) CC-COMPAT (0.0.26 L3) — the `--ide-bridge` hook shapes against the installed Claude Code.
    findings.extend(ide_bridge_version_findings(surface))
    # 6b-key) NO-API-KEY-GUARD (0.0.26 L4) — a key/token in the env would move Claude Code off the login.
    findings.extend(login_override_findings())
    # 6b-g) 0.0.29 lane G (G-Q1) — a left-over setting nothing reads any more.
    findings.extend(unused_settings_findings(surface))

    # 6c) TM.S1 — run mode. Flag a hand-edited invalid `settings.mode` (read_mode stays safe/
    # local, but doctor must SEE it); the local default is never an error.
    try:
        from ..run_mode import is_valid_mode, stored_mode
        raw = stored_mode(surface)
        if raw is not None and not is_valid_mode(raw):
            findings.append(DoctorFinding(
                "error", "bad-mode",
                f"settings.mode is '{raw}' — not a valid run mode; expected local|team "
                f"(reading as local)"))
    except (ImportError, AttributeError, OSError):
        # Type (iv): the stored mode is UNREADABLE, and `read_mode` degrades to LOCAL for exactly
        # this case — so there is no hand-edited invalid value to flag. The mode itself is reported
        # (loudly, with the team verdict) by the `mode_report` block below, which is where a reader
        # looks for "what mode am I in"; a second notice here would say the same thing twice.
        pass

    # the run-mode surface: the current mode + the same team-readiness preflight `mode` shows,
    # plus (TM.S5) the ONE health verdict the badge/mode/in-chat use — a broken team connection
    # is never silent in doctor, and trouble carries the work-locally offer.
    #
    # D5 — built INCREMENTALLY, and never discarded. The old handler reset the whole block to ""
    # on any error, which threw away text ALREADY COMPUTED: the mode line, the preflight, and —
    # worst — the CM.S2 degrade notice ("this read came from the LOCAL fallback, not shared team
    # memory") and the CM.S4 local-only backlog. A failure in the LAST of those lines therefore
    # erased the loud notices the earlier ones had just earned, and doctor rendered no team section
    # at all: indistinguishable, to a reader, from "nothing to say about team".
    mode_report = ""
    try:
        from ..run_mode import mode_line, read_mode, team_preflight, TEAM
        mode_report = mode_line(surface)
        mode_report += "\n" + team_preflight(surface).render()
        if read_mode(surface) == TEAM:
            import os as _os
            from .. import team_health
            from ..degrade import resolve_read_routing
            verdict = team_health.check(surface, environ=_os.environ)
            mode_report += "\n" + team_health.status_block(verdict)
            # CM.S2 (C-2) — when a team-mode READ is actually served from the LOCAL fallback,
            # name it explicitly (env-var NAME + failure class), reusing the SAME cached verdict
            # above so doctor's read-degrade line can never disagree with the health badge.
            routing = resolve_read_routing(surface, environ=_os.environ)
            if routing.degraded and routing.notice is not None:
                mode_report += "\n" + routing.notice.render()
            # CM.S4 (C-4) — the local-only backlog: count + oldest age + last-failure class,
            # reusing the SAME `routing` verdict above so the pending count can never disagree
            # with the degrade notice (one routing input, no second probe).
            from ..flush_liveness import pending_status
            ps = pending_status(surface, routing=routing, environ=_os.environ)
            if ps is not None:
                mode_report += "\n" + ps.doctor_line()
    except (ImportError, OSError, AttributeError) as exc:
        # KEEP everything computed so far and APPEND the honest gap. Silence here would be read as
        # "the connection is fine"; it is not known to be anything.
        mode_report = (mode_report + "\n" if mode_report else "") + (
            f"⚠ team status could not be determined ({type(exc).__name__}) — treat the connection "
            f"as UNVERIFIED: mokata cannot say whether reads are served by shared team memory or "
            f"the LOCAL fallback. Run `mokata mode` / `mokata sync` once the store is reachable.")

    # 6) code-graph guidance (Stage 25 Part B) — actionable, not just status.
    hint = ""
    try:
        from ..knowledge import graph_guidance
        hint = graph_guidance(surface)
    except (ImportError, OSError):
        # Type (iv): the graph HINT is advisory prose ("wire a code graph to get X") — it is not a
        # check, has no verdict, and asserts nothing when absent. The code graph's own degrade (the
        # grep floor) is announced by `note_degraded("code-graph", ...)` at the query sites, so a
        # missing hint here hides nothing.
        hint = ""

    return DoctorReport(findings, graph_hint=hint, mode_report=mode_report,
                        degrade_report=render_degrade_report())
