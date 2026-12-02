#!/usr/bin/env python3
"""The five-minute exit criterion, checked without a human (0.0.30 lane D, FR-1/FR-3).

"A fresh install reaches a real result in five minutes" is a claim about the README. So this check
starts from the README, not from commands of its own:

  1. README PARSE. The FIRST fenced block under `## Install` must equal the plugin route's lines as
     `scripts/directory_listing.py` holds them for the current listing state (two lines while the
     community listing is pending), followed by the literal `/mokata:setup full`. Derived, so a
     pending listing is not a red.
  2. PR GATE (`--mode pr`). The parsed lines run with exactly two NAMED substitutions, recorded in
     the artifact: `marketplace-source` (the README's marketplace becomes this checkout) and
     `find-links` (the checkout's wheel is served to uv; the pin may not be on PyPI yet). Nothing
     else may differ, and `grade()` re-derives every step to prove it. An in-app `/plugin …` line
     runs as the headless `claude plugin …` — the same command, Claude Code's own CLI form.
     `/mokata:setup full` expands to the preview → `--yes --plan <digest>` pair READ FROM
     `setup.md`, so the template is exercised, not a copy of it.
  3. RELEASE GATE (`--mode published`): the README lines unmodified, against the published
     marketplace and PyPI. Zero substitutions.
  4. CLOCK. Starts at the first README command; excludes the harness (Claude Code, uv) and the
     checker's own measurements (the warm re-run, the lock compile, the model size query).
  5. PHASES, recorded apart: `seconds_download` (cold run minus warm run of the same fetch),
     `bytes_download` (resolved wheel sizes from `uv pip compile --format pylock.toml`, plus the
     model's Hugging Face size), `seconds_setup`, `seconds_to_tour`, `retries` (one retry on a
     registry error is allowed, and recorded).
  6. GATE: `seconds_to_tour - seconds_download <= 300` on Linux and Windows; macOS records only.
     The five-minute claim excludes the transfer and the README says so, with its size.
  7. ASSERTIONS: the tour names a symbol the fixture defines, and a caller `path:line`, re-read from
     disk, holds a call. The closing block shows the code graph BUILDING (the PR fixture is sized
     so the background build is still running when setup ends).
  8. FIXTURE: a generated ~600-file Python + TypeScript + Go repo with real call edges.

`grade()` is pure: the record in, the verdict out. Every way this check could lie is a unit test.

Spawns: fixed argv, never a shell. README lines are split with `shlex`, never handed to one.

Usage:
  python scripts/first_run_check.py --route plugin --mode pr --find-links DIST --out record.json
  python scripts/first_run_check.py --route plugin --mode published --out record.json
  python scripts/first_run_check.py --route cli --mode pr --find-links DIST --out record.json
Exit 0 = the gate holds; 1 = it does not (each failure printed); 2 = the README is not the shape.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import directory_listing as DL  # noqa: E402

ROUTE_PLUGIN = "plugin"
ROUTE_CLI = "cli"
SETUP_LINE = "/mokata:setup full"
#: The README's CLI-route block (the install options section). Two commands (ruling J6).
CLI_BLOCK = ('uv tool install "mokata[full]"', "mokata setup claude --mode full")
#: The ONLY substitutions the PR gate may make. `published` mode makes none.
ALLOWED_SUBSTITUTIONS = ("marketplace-source", "find-links")
GATE_SECONDS = 300
GATED_OS = ("linux", "windows")
MAX_RETRIES = 1
#: The recording slot (J7: recorded once, by hand) and the still that stands in until it exists.
RECORDING_SLOT = "docs/assets/first-run.gif"
RECORDING_STILL = "docs/assets/first-run.svg"
PR_FIXTURE_FILES = 600
README_FIXTURE_FILES = 12
MEASURED_JSON = os.path.join(REPO_ROOT, "tests", "data", "first_run_measured.json")
LINK_MBPS = 25

_TOUR_HEAD = "mokata · tour — on this repository"
_BUILDING = "code graph: building in the background"
_BUILT = "code graph: built"
_REGISTRY = re.compile(
    r"Failed to fetch|failed to download|HTTP status (?:server|client) error|\b50[234]\b|"
    r"Connection (?:reset|refused|aborted)|timed out|error sending request|"
    r"Temporary failure in name resolution|Could not connect|ECONNRESET|ETIMEDOUT",
    re.IGNORECASE)


class ReadmeShapeError(ValueError):
    """The README (or the setup template) is not the shape the check reads."""


# =================================================================================================
# README and template parsing (pure)
# =================================================================================================

def _section(text: str, heading: str) -> Optional[str]:
    m = re.search(r"(?m)^## " + re.escape(heading) + r"[ \t]*$", text)
    if m is None:
        return None
    rest = text[m.end():]
    nxt = re.search(r"(?m)^## ", rest)
    return rest[:nxt.start()] if nxt else rest


def _first_block(body: str) -> Optional[List[str]]:
    m = re.search(r"(?m)^```[^\n]*\n(.*?)^```", body, re.DOTALL)
    if m is None:
        return None
    return [ln.strip() for ln in m.group(1).splitlines() if ln.strip()]


def readme_install_block(text: str) -> List[str]:
    """The lines of the FIRST fenced block under `## Install`."""
    body = _section(text, "Install")
    if body is None:
        raise ReadmeShapeError("the README has no `## Install` heading")
    block = _first_block(body)
    if not block:
        raise ReadmeShapeError("no fenced block under `## Install`")
    return block


def readme_cli_block(text: str) -> List[str]:
    """The lines of the first fenced block under `## Install options` (the CLI route)."""
    body = _section(text, "Install options")
    if body is None:
        raise ReadmeShapeError("the README has no `## Install options` heading")
    block = _first_block(body)
    if not block:
        raise ReadmeShapeError("no fenced block under `## Install options`")
    return block


def plugin_route_lines(listed: Optional[bool] = None) -> List[str]:
    """The plugin route's install lines for the listing state, as `directory_listing` holds them.
    The listed state's one line is `directory_listing`'s to define; until it does, a LISTED flag
    is refused here rather than guessed."""
    listed = DL.LISTED if listed is None else listed
    if listed:
        lines = getattr(DL, "LISTED_INSTALL_COMMANDS", None)
        if not lines:
            raise ReadmeShapeError("directory_listing.LISTED is True but it defines no "
                                   "LISTED_INSTALL_COMMANDS: the listed state's install line is "
                                   "directory_listing's to state before the flag flips")
        return list(lines)
    return list(DL.INSTALL_COMMANDS)


def expected_install_block(listed: Optional[bool] = None) -> List[str]:
    return plugin_route_lines(listed) + [SETUP_LINE]


def _template_section(setup_md: str, route: str) -> str:
    want = "Plugin route" if route == ROUTE_PLUGIN else "CLI route"
    m = re.search(r"(?m)^## \d+\. " + re.escape(want) + r"[ \t]*$", setup_md)
    if m is None:
        raise ReadmeShapeError(f"setup.md has no `## N. {want}` section")
    rest = setup_md[m.end():]
    nxt = re.search(r"(?m)^## ", rest)
    return rest[:nxt.start()] if nxt else rest


def _step(line: str, mode: str, root: Optional[str], digest: Optional[str]) -> Dict:
    tokens = shlex.split(line)
    env: Dict[str, str] = {}
    while tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
        k, v = tokens.pop(0).split("=", 1)
        env[k] = v
    out = []
    for t in tokens:
        if "$ROOT" in t:
            if root is None:
                raise ReadmeShapeError("setup.md's plugin route needs the plugin root")
            t = t.replace("$ROOT", root)
        t = t.replace("<mode>", mode)
        if digest is not None:
            t = t.replace("<digest>", digest)
        out.append(t)
    return {"env": env, "argv": out}


def expand_setup(setup_md: str, route: str, mode: str, *, root: Optional[str] = None,
                 digest: Optional[str] = None) -> Tuple[Dict, Dict]:
    """`/mokata:setup <mode>` (plugin) or `mokata setup claude --mode <mode>` (CLI) as the setup
    template runs it: the preview line, then the `--yes` line, read from the template's own fenced
    blocks. `digest` None leaves `<digest>` in place (the preview prints it)."""
    body = _template_section(setup_md, route)
    lines = []
    for block in re.findall(r"(?m)^```bash\n(.*?)^```", body, re.DOTALL):
        lines += [ln.strip() for ln in block.splitlines() if "setup claude" in ln]
    preview = [ln for ln in lines if "--preview" in ln]
    apply_ = [ln for ln in lines if "--yes" in ln]
    if len(preview) != 1 or len(apply_) != 1:
        raise ReadmeShapeError(f"setup.md's {route} route does not hold exactly one preview line "
                               f"and one --yes line (found {len(preview)} and {len(apply_)})")
    return _step(preview[0], mode, root, digest), _step(apply_[0], mode, root, digest)


_DIGEST = re.compile(r"--yes --plan ([0-9a-f]{6,64})\s*$", re.MULTILINE)


def digest_of(preview_output: str) -> Optional[str]:
    m = _DIGEST.search(preview_output or "")
    return m.group(1) if m else None


# =================================================================================================
# Substitutions (pure)
# =================================================================================================

def substitution(name: str, from_: Optional[str], to: str, *, env: Optional[str] = None) -> Dict:
    """One NAMED substitution. An argument substitution replaces the README token `from_` by `to`;
    an environment one (`env`) sets that variable on every step."""
    row = {"name": name, "from": from_, "to": to}
    if env:
        row["env"] = env
    return row


def translate(line: str) -> List[str]:
    """A README line as argv. An in-app `/plugin …` command runs as `claude plugin …` (Claude
    Code's headless form of the same command). Split with shlex; never given to a shell."""
    argv = shlex.split(line)
    if not argv:
        raise ReadmeShapeError("an empty README line")
    if argv[0] == "/plugin":
        return ["claude", "plugin"] + argv[1:]
    if argv[0].startswith("/"):
        raise ReadmeShapeError(f"{argv[0]} is a slash command with no headless form; it expands "
                               "from its template")
    return argv


def apply_substitutions(argv: List[str], subs: Iterable[Dict]) -> Tuple[List[str], Dict[str, str]]:
    out, env = list(argv), {}
    for s in subs:
        if s.get("env"):
            env[s["env"]] = s["to"]
        else:
            out = [s["to"] if a == s["from"] else a for a in out]
    return out, env


def _is_setup_line(line: str) -> bool:
    if line == SETUP_LINE:
        return True
    try:
        argv = shlex.split(line)
    except ValueError:
        return False
    return argv[:3] == ["mokata", "setup", "claude"]


def _setup_mode(line: str) -> str:
    if line == SETUP_LINE:
        return line.split()[-1]
    argv = shlex.split(line)
    return argv[argv.index("--mode") + 1] if "--mode" in argv else "full"


# =================================================================================================
# The tour, retries, transfer (pure)
# =================================================================================================

_TOUR_NAME = re.compile(r"(?m)^1\) Callers — `([^`]+)`")
_TOUR_ROW = re.compile(r"^ {4}([^\s\[][^\s]*?):(\d+)\s")


def parse_tour(text: str) -> Tuple[Optional[str], List[Tuple[str, int]]]:
    """(the function the tour picked, its caller rows as (path, line)); (None, []) when it picked
    none."""
    m = _TOUR_NAME.search(text or "")
    if m is None:
        return None, []
    rows = []
    for line in text[m.end():].splitlines()[1:]:
        if line.startswith("    ["):
            break
        r = _TOUR_ROW.match(line)
        if r:
            rows.append((r.group(1), int(r.group(2))))
    return m.group(1), rows


def is_registry_error(text: str) -> bool:
    return bool(text) and _REGISTRY.search(text) is not None


def transfer_phrase(nbytes: int, mbps: int = LINK_MBPS) -> str:
    secs = nbytes * 8 / (mbps * 1_000_000)
    if secs < 90:
        return f"≈{round(secs)} s at {mbps} Mbps"
    return f"≈{round(secs / 60)} min at {mbps} Mbps"


_PLATFORM_TAGS = {"linux": ("manylinux", "musllinux", "linux"), "macos": ("macosx",),
                  "windows": ("win",)}
_PY_TAGS = ("cp312", "abi3", "py3", "py2.py3")


def _wheel_name(w: Dict) -> str:
    return w.get("name") or (w.get("url") or "").rsplit("/", 1)[-1]


def pylock_bytes(toml_text: str, os_name: str, arch: Optional[str] = None) -> Tuple[int, List[str]]:
    """The download a pylock.toml resolves to on `os_name`: per package, one wheel for this
    platform (a universal one otherwise). Packages with no such wheel are returned unsized."""
    import tomllib
    data = tomllib.loads(toml_text)
    total, unsized = 0, []
    for pkg in data.get("packages", []):
        wheels = [w for w in pkg.get("wheels", []) if isinstance(w.get("size"), int)]
        pick = None
        plat = [w for w in wheels if any(t in _wheel_name(w) for t in _PLATFORM_TAGS[os_name])
                and (arch is None or arch in _wheel_name(w))]
        plat = [w for w in plat if any(t in _wheel_name(w) for t in _PY_TAGS)] or plat
        if plat:
            pick = plat[0]
        else:
            pick = next((w for w in wheels if _wheel_name(w).endswith("-none-any.whl")), None)
        if pick is None:
            unsized.append(pkg.get("name", "?"))
        else:
            total += pick["size"]
    return total, unsized


# =================================================================================================
# The grader (pure)
# =================================================================================================

@dataclass
class Verdict:
    failures: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures


def _num(rec: Dict, key: str) -> Optional[float]:
    v = rec.get(key)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def grade(record: Dict, *, expected_lines: List[str], setup_md: str,
          read_line: Callable[[str, int], Optional[str]]) -> Verdict:
    """The verdict on one run. Pure: reads `record`, the setup template's text and the disk through
    `read_line`; changes nothing."""
    rec = copy.deepcopy(record)
    v = Verdict()
    route, mode = rec.get("route"), rec.get("mode")
    lines = list(rec.get("readme_lines") or [])
    if lines != list(expected_lines):
        v.failures.append(f"the README block {lines} is not the expected {list(expected_lines)}")

    # -- substitutions: named, allowed, and nothing else differs
    subs = list(rec.get("substitutions") or [])
    names = [s.get("name") for s in subs]
    if mode == "published" and subs:
        v.failures.append(f"published mode runs the README verbatim, but {names} were substituted")
    elif mode not in ("pr", "published"):
        v.failures.append(f"unknown mode {mode!r}")
    for n in names:
        if n not in ALLOWED_SUBSTITUTIONS:
            v.failures.append(f"substitution {n!r} is not one of the two named "
                              f"{ALLOWED_SUBSTITUTIONS}")
    if len(set(names)) != len(names):
        v.failures.append(f"a substitution is named twice: {names}")
    _sub_argv, sub_env = apply_substitutions([], subs)

    steps = list(rec.get("steps") or [])
    install_lines = [ln for ln in lines if not _is_setup_line(ln)]
    if [s.get("readme") for s in steps] != install_lines:
        v.failures.append(f"the steps run {[s.get('readme') for s in steps]}, not the README's "
                          f"{install_lines}")
    for s in steps:
        try:
            want_argv, want_env = apply_substitutions(translate(s.get("readme", "")), subs)
        except (ReadmeShapeError, ValueError) as exc:
            v.failures.append(f"README line {s.get('readme')!r} cannot run: {exc}")
            continue
        if s.get("argv") != want_argv or (s.get("env") or {}) != want_env:
            v.failures.append(f"unnamed substitution in {s.get('readme')!r}: ran {s.get('argv')} "
                              f"env {s.get('env') or {}}, the named substitutions give "
                              f"{want_argv} env {want_env}")

    setup_lines = [ln for ln in lines if _is_setup_line(ln)]
    if len(setup_lines) != 1:
        v.failures.append(f"the README block holds {len(setup_lines)} setup lines, not one")
    else:
        try:
            want = expand_setup(setup_md, route, _setup_mode(setup_lines[0]),
                                root=rec.get("plugin_root"), digest=rec.get("digest"))
        except ReadmeShapeError as exc:
            v.failures.append(f"the setup template cannot expand: {exc}")
            want = None
        got = list(rec.get("setup_steps") or [])
        if want is not None:
            want = [dict(w, env=dict(w["env"], **sub_env)) for w in want]
            if len(got) != 2 or any(g.get("argv") != w["argv"] or (g.get("env") or {}) != w["env"]
                                    for g, w in zip(got, want)):
                v.failures.append(f"unnamed substitution in the setup step: ran "
                                  f"{[(g.get('argv'), g.get('env')) for g in got]}, setup.md gives "
                                  f"{[(w['argv'], w['env']) for w in want]}")

    # -- the clock
    to_tour, download = _num(rec, "seconds_to_tour"), _num(rec, "seconds_download")
    if to_tour is None or download is None:
        v.failures.append("the clock is missing: seconds_to_tour and seconds_download are both "
                          "required")
    else:
        excluded = to_tour - download
        if rec.get("os") in GATED_OS:
            if excluded > GATE_SECONDS:
                v.failures.append(f"{excluded:.0f} s to the tour excluding the download "
                                  f"({to_tour:.0f} s - {download:.0f} s) — the gate is "
                                  f"{GATE_SECONDS} s on {rec.get('os')}")
        else:
            v.notes.append(f"{rec.get('os')}: record only — {excluded:.0f} s to the tour "
                           f"excluding the download")

    # -- retries
    retries = rec.get("retries", 0)
    reasons = list(rec.get("retry_reasons") or [])
    if not isinstance(retries, int) or retries < 0:
        v.failures.append(f"retries {retries!r} is not a count")
    elif retries > MAX_RETRIES:
        v.failures.append(f"{retries} retries; one registry-error retry is allowed")
    elif len(reasons) != retries:
        v.failures.append(f"{retries} retries recorded with {len(reasons)} reasons")
    elif not all(is_registry_error(r) for r in reasons):
        v.failures.append(f"a retry that was not a registry error: {reasons}")
    elif retries:
        v.notes.append(f"retries: {retries} (registry error: {reasons[0][:120]})")

    # -- the tour on the fixture
    name, rows = parse_tour(rec.get("tour") or "")
    symbols = set(rec.get("fixture_symbols") or [])
    if name is None:
        v.failures.append("the tour named no function with callers")
    else:
        if name not in symbols:
            v.failures.append(f"the tour named `{name}`, which the fixture does not define "
                              f"({sorted(symbols)})")
        call = re.compile(r"\b" + re.escape(name) + r"\s*\(")
        held = [(p, n) for p, n in rows if call.search(read_line(p, n) or "")]
        if not held:
            v.failures.append(f"no real caller: none of the tour's rows {rows}, re-read from "
                              f"disk, holds a call to `{name}`")
    closing = rec.get("closing") or ""
    if _BUILDING not in closing or _BUILT in closing:
        v.failures.append(f"the closing block does not show the code graph BUILDING: {closing!r}")
    return v


# =================================================================================================
# The fixture
# =================================================================================================

SYMBOLS = ("apply_discount", "formatInvoice", "ValidateOrder")

_PRICING = "def apply_discount(total, rate):\n    return round(total * (1 - rate), 2)\n"
_INVOICE = ('export function formatInvoice(total: number): string {\n'
            '  return "$" + total.toFixed(2)\n}\n')
_ORDER = ('package svc\n\nimport "errors"\n\ntype Order struct{ Total float64 }\n\n'
          'func ValidateOrder(o Order) error {\n\tif o.Total < 0 {\n'
          '\t\treturn errors.New("negative total")\n\t}\n\treturn nil\n}\n')


def _write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def make_fixture(root: str, files: int = PR_FIXTURE_FILES) -> List[str]:
    """A deterministic Python + TypeScript + Go repo of `files` files: three defined functions and
    the rest of the files calling them (real call edges). Returns the defined symbols."""
    if files < 6:
        raise ValueError("the fixture needs at least one caller per language")
    per, extra = divmod(files - 3, 3)
    _write(os.path.join(root, "src", "pricing.py"), _PRICING)
    _write(os.path.join(root, "web", "invoice.ts"), _INVOICE)
    _write(os.path.join(root, "svc", "order.go"), _ORDER)
    for i in range(1, per + extra + 1):
        _write(os.path.join(root, "src", f"orders_{i:03d}.py"),
               f"from pricing import apply_discount\n\n\ndef order_total_{i:03d}(items):\n"
               f"    return apply_discount(sum(items), 0.1)\n")
    for i in range(1, per + 1):
        _write(os.path.join(root, "web", f"view_{i:03d}.ts"),
               f'import {{ formatInvoice }} from "./invoice"\n\n'
               f"export function renderView{i:03d}(total: number): string {{\n"
               f"  return formatInvoice(total)\n}}\n")
        _write(os.path.join(root, "svc", f"handler_{i:03d}.go"),
               f"package svc\n\nfunc Handle{i:03d}(o Order) error {{\n\treturn ValidateOrder(o)\n}}\n")
    return list(SYMBOLS)


def commit_fixture(root: str, env: Optional[Dict[str, str]] = None) -> None:
    """Two commits, the shared function last, so it is the most recently changed definition."""
    ident = ["-c", "user.email=first-run@example.invalid", "-c", "user.name=first-run",
             "-c", "commit.gpgsign=false"]
    pricing = os.path.join("src", "pricing.py")
    for argv in (["git", "init", "-q"],
                 ["git", "add", "-A", "--", ".", ":!" + pricing.replace(os.sep, "/")],
                 ["git"] + ident + ["commit", "-q", "-m", "the callers"],
                 ["git", "add", "-A"],
                 ["git"] + ident + ["commit", "-q", "-m", "change the discount"]):
        subprocess.run(argv, cwd=root, env=env, check=True, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL)


def load_measured(path: str = MEASURED_JSON) -> Dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# =================================================================================================
# The live run (CI only: a network, Claude Code and uv)
# =================================================================================================

def _os_name() -> str:
    return ("windows" if sys.platform.startswith("win") else
            "macos" if sys.platform == "darwin" else "linux")


class _Clock:
    """Seconds the USER waits: only README steps add to it."""

    def __init__(self) -> None:
        self.t = 0.0


def _run(argv: List[str], env: Dict[str, str], cwd: str) -> Tuple[int, str, float]:
    exe = shutil.which(argv[0], path=env.get("PATH"))
    if not exe:
        return 127, f"`{argv[0]}` is not on PATH", 0.0
    t0 = time.monotonic()
    res = subprocess.run([exe] + argv[1:], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = res.stdout + res.stderr
    print(f"$ {' '.join(argv)}\n{out}", flush=True)
    return res.returncode, out, time.monotonic() - t0


def _run_user_step(argv, env, cwd, clock: _Clock, rec: Dict) -> Tuple[int, str]:
    """A README step: timed into the clock; one retry on a registry error, recorded."""
    rc, out, secs = _run(argv, env, cwd)
    clock.t += secs
    if rc != 0 and is_registry_error(out) and rec["retries"] < MAX_RETRIES:
        rec["retries"] += 1
        rec["retry_reasons"].append(next((ln for ln in out.splitlines()
                                          if is_registry_error(ln)), out[-200:]))
        rc, out, secs = _run(argv, env, cwd)
        clock.t += secs
    return rc, out


def _stream_until_tour(argv, env, cwd, clock: _Clock) -> Tuple[int, str, Optional[float], float]:
    """Run the setup's `--yes` step; stamp the clock when the tour's first line appears."""
    exe = shutil.which(argv[0], path=env.get("PATH"))
    if not exe:
        return 127, f"`{argv[0]}` is not on PATH", None, 0.0
    t0 = time.monotonic()
    proc = subprocess.Popen([exe] + argv[1:], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace")
    seen, at = [], None
    for line in proc.stdout:
        if at is None and line.startswith(_TOUR_HEAD):
            at = clock.t + (time.monotonic() - t0)
        seen.append(line)
        print(line, end="", flush=True)
    rc = proc.wait()
    secs = time.monotonic() - t0
    clock.t += secs
    return rc, "".join(seen), at, secs


def _tour_and_closing(output: str) -> Tuple[str, str]:
    at = output.find(_TOUR_HEAD)
    if at < 0:
        return "", ""
    tour = output[at:]
    closing = "\n".join(ln for ln in tour.splitlines() if "code graph:" in ln)
    return tour, closing


def _model_bytes(checkout: str) -> Tuple[Optional[int], str]:
    """The model's size from the Hugging Face API (a measurement, outside the clock)."""
    import urllib.request
    with open(os.path.join(checkout, "src", "mokata", "memory", "embed.py"), encoding="utf-8") as fh:
        m = re.search(r'^MODEL2VEC_MODEL = "([^"]+)"', fh.read(), re.MULTILINE)
    if not m:
        return None, "no model id in embed.py"
    url = f"https://huggingface.co/api/models/{m.group(1)}?blobs=true"
    try:
        with urllib.request.urlopen(url) as resp:            # noqa: S310 — fixed https URL
            data = json.load(resp)
    except (OSError, ValueError) as exc:
        return None, f"{url}: {exc}"
    return sum(int(s.get("size") or 0) for s in data.get("siblings", [])), url


def _lock_bytes(spec: str, env: Dict[str, str], work: str) -> Tuple[Optional[int], List[str]]:
    req = os.path.join(work, "requirements.in")
    lock = os.path.join(work, "pylock.toml")
    with open(req, "w", encoding="utf-8") as fh:
        fh.write(spec + "\n")
    rc, _out, _s = _run(["uv", "pip", "compile", req, "--format", "pylock.toml",
                         "--python-version", "3.12", "-o", lock, "-q"], env, work)
    if rc != 0 or not os.path.isfile(lock):
        return None, ["(uv pip compile failed)"]
    with open(lock, encoding="utf-8") as fh:
        return pylock_bytes(fh.read(), _os_name())


def _plugin_root(env: Dict[str, str], work: str) -> Optional[str]:
    rc, out, _s = _run(["claude", "plugin", "list", "--json"], env, work)
    if rc != 0:
        return None
    try:
        rows = json.loads(out[out.index("["):out.rindex("]") + 1])
    except ValueError:
        return None
    row = next((r for r in rows if r.get("id") == "mokata@mostack"), None)
    if not row:
        return None
    root = row.get("installPath") or row.get("readFromFolder")
    if root and not os.path.isfile(os.path.join(root, ".claude-plugin", "plugin.json")):
        root = row.get("readFromFolder")
    return root


def _base_env(work: str) -> Dict[str, str]:
    env = dict(os.environ)
    for k in ("PYTHONPATH", "MOKATA_HOOK", "MOKATA_PYTHON", "CLAUDE_PLUGIN_ROOT",
              "CLAUDE_PLUGIN_DATA", "UV_FIND_LINKS"):
        env.pop(k, None)
    # a clean machine: a cold uv cache and an empty Claude Code config, whatever ran before
    env["UV_CACHE_DIR"] = os.path.join(work, "uv-cache")
    env["CLAUDE_CONFIG_DIR"] = os.path.join(work, "claude-config")
    return env


def _new_record(route: str, mode: str, lines: List[str], subs: List[Dict]) -> Dict:
    return {"route": route, "mode": mode, "os": _os_name(), "readme_lines": lines,
            "substitutions": subs, "steps": [], "setup_steps": [], "retries": 0,
            "retry_reasons": [], "harness": [], "measurements": {}}


def run_plugin_route(checkout: str, mode: str, find_links: Optional[str], work: str) -> Dict:
    with open(os.path.join(checkout, "README.md"), encoding="utf-8") as fh:
        lines = readme_install_block(fh.read())
    subs = [] if mode == "published" else [
        substitution("marketplace-source", "JasGujral/mokata-oss", os.path.abspath(checkout)),
        substitution("find-links", None, os.path.abspath(find_links), env="UV_FIND_LINKS")]
    rec = _new_record(ROUTE_PLUGIN, mode, lines, subs)
    env = _base_env(work)
    _a, sub_env = apply_substitutions([], subs)
    repo = os.path.join(work, "shop")
    rec["fixture_symbols"] = make_fixture(repo, PR_FIXTURE_FILES)
    commit_fixture(repo, env)
    clock = _Clock()
    for line in lines:
        if _is_setup_line(line):
            continue
        argv, step_env = apply_substitutions(translate(line), subs)
        rc, _out = _run_user_step(argv, dict(env, **step_env), repo, clock, rec)
        rec["steps"].append({"readme": line, "argv": argv, "env": step_env, "rc": rc})
        if rc != 0:
            rec["error"] = f"{line!r} exited {rc}"
            return rec
    root = _plugin_root(env, repo)
    if not root:
        rec["error"] = "the installed plugin is not in `claude plugin list`"
        return rec
    with open(os.path.join(root, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
        version = json.load(fh)["version"]
    spec = f"mokata[full]=={version}"
    # the MCP server's first start fetches the pinned env: cold (the user waits), then warm (ours)
    fetch = ["uvx", "--python", ">=3.12", "--from", spec, "python", "-c", ""]
    start = clock.t
    rc, _out = _run_user_step(fetch, dict(env, **sub_env), repo, clock, rec)
    cold = clock.t - start
    rc_w, _o, warm = _run(fetch, dict(env, **sub_env), repo)
    rec["measurements"]["env_fetch"] = {"cold_rc": rc, "cold_seconds": cold, "warm_rc": rc_w,
                                        "warm_seconds": warm}
    if rc != 0:
        rec["error"] = f"the plugin env fetch exited {rc}"
        return rec
    rec["seconds_download"] = max(0.0, cold - warm)
    rec["plugin_root"] = root.replace("\\", "/")
    rec["version"] = version
    return _finish(rec, env, sub_env, repo, work, clock, checkout, spec,
                   setup_md_path=os.path.join(root, "src", "mokata", "templates", "commands",
                                              "setup.md"),
                   env_extra={})


def run_cli_route(checkout: str, mode: str, find_links: Optional[str], work: str) -> Dict:
    with open(os.path.join(checkout, "README.md"), encoding="utf-8") as fh:
        lines = readme_cli_block(fh.read())
    subs = [] if mode == "published" else [
        substitution("find-links", None, os.path.abspath(find_links), env="UV_FIND_LINKS")]
    rec = _new_record(ROUTE_CLI, mode, lines, subs)
    env = _base_env(work)
    tools, bins = os.path.join(work, "uv-tools"), os.path.join(work, "uv-bin")
    env.update(UV_TOOL_DIR=tools, UV_TOOL_BIN_DIR=bins)
    env["PATH"] = bins + os.pathsep + env.get("PATH", "")
    _a, sub_env = apply_substitutions([], subs)
    repo = os.path.join(work, "shop")
    rec["fixture_symbols"] = make_fixture(repo, PR_FIXTURE_FILES)
    commit_fixture(repo, env)
    clock = _Clock()
    for line in lines:
        if _is_setup_line(line):
            continue
        argv, step_env = apply_substitutions(translate(line), subs)
        start = clock.t
        rc, _out = _run_user_step(argv, dict(env, **step_env), repo, clock, rec)
        rec["steps"].append({"readme": line, "argv": argv, "env": step_env, "rc": rc})
        if rc != 0:
            rec["error"] = f"{line!r} exited {rc}"
            return rec
        if argv[:3] == ["uv", "tool", "install"]:
            # the warm run of the same install, from the now-warm cache (ours, off the clock)
            _rc, _o, warm = _run(argv + ["--reinstall"], dict(env, **step_env), repo)
            rec["seconds_download"] = max(0.0, (clock.t - start) - warm)
            rec["measurements"]["install"] = {"cold_seconds": clock.t - start,
                                              "warm_seconds": warm}
    return _finish(rec, env, sub_env, repo, work, clock, checkout, 'mokata[full]',
                   setup_md_path=os.path.join(checkout, "src", "mokata", "templates", "commands",
                                              "setup.md"),
                   env_extra={})


def _finish(rec, env, sub_env, repo, work, clock: _Clock, checkout, spec, *, setup_md_path,
            env_extra) -> Dict:
    with open(setup_md_path, encoding="utf-8") as fh:
        setup_md = fh.read()
    route = rec["route"]
    preview, _apply = expand_setup(setup_md, route, "full", root=rec.get("plugin_root"))
    pv_env = dict(env, **preview["env"], **sub_env, **env_extra)
    t_setup = clock.t
    rc, out, secs = _run(preview["argv"], pv_env, repo)
    clock.t += secs
    rec["setup_steps"].append({"readme": rec["readme_lines"][-1], "argv": preview["argv"],
                               "env": dict(preview["env"], **sub_env), "rc": rc})
    digest = digest_of(out) if route == ROUTE_PLUGIN else None
    if rc != 0 or (route == ROUTE_PLUGIN and not digest):
        rec["error"] = f"the setup preview exited {rc} (digest {digest})"
        return rec
    rec["digest"] = digest
    _p, apply_ = expand_setup(setup_md, route, "full", root=rec.get("plugin_root"), digest=digest)
    rc, out, at, _secs = _stream_until_tour(apply_["argv"], dict(env, **apply_["env"], **sub_env,
                                                                   **env_extra), repo, clock)
    rec["setup_steps"].append({"readme": rec["readme_lines"][-1], "argv": apply_["argv"],
                               "env": dict(apply_["env"], **sub_env), "rc": rc})
    rec["seconds_setup"] = clock.t - t_setup
    rec["seconds_to_tour"] = at
    rec["tour"], rec["closing"] = _tour_and_closing(out)
    if rc != 0:
        rec["error"] = f"setup exited {rc}"
    lock_bytes, unsized = _lock_bytes(spec if "==" in spec else spec, dict(env, **sub_env), work)
    model, source = _model_bytes(checkout)
    rec["measurements"]["bytes"] = {"wheels": lock_bytes, "unsized": unsized, "model": model,
                                    "model_source": source}
    rec["bytes_download"] = (lock_bytes or 0) + (model or 0) if lock_bytes is not None else None
    return rec


def _reader(repo: str) -> Callable[[str, int], Optional[str]]:
    def read_line(path: str, line: int) -> Optional[str]:
        full = os.path.join(repo, path)
        try:
            with open(full, encoding="utf-8", errors="replace") as fh:
                for n, text in enumerate(fh, 1):
                    if n == line:
                        return text
        except OSError:
            return None
        return None
    return read_line


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--route", choices=(ROUTE_PLUGIN, ROUTE_CLI), required=True)
    ap.add_argument("--mode", choices=("pr", "published"), default="pr")
    ap.add_argument("--checkout", default=REPO_ROOT)
    ap.add_argument("--find-links", default=None)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    if args.mode == "pr" and not args.find_links:
        ap.error("--mode pr needs --find-links (the checkout's wheel)")
    with open(os.path.join(args.checkout, "README.md"), encoding="utf-8") as fh:
        readme = fh.read()
    try:
        expected = (expected_install_block() if args.route == ROUTE_PLUGIN else list(CLI_BLOCK))
        got = readme_install_block(readme) if args.route == ROUTE_PLUGIN else readme_cli_block(readme)
    except ReadmeShapeError as exc:
        print(f"FAIL [readme] {exc}", flush=True)
        return 2
    if got != expected:
        print(f"FAIL [readme] the block is {got}, expected {expected}", flush=True)
        return 2
    work = tempfile.mkdtemp(prefix="mk-first-run-")
    runner = run_plugin_route if args.route == ROUTE_PLUGIN else run_cli_route
    rec = runner(args.checkout, args.mode, args.find_links, work)
    setup_md_path = (os.path.join(rec["plugin_root"], "src", "mokata", "templates", "commands",
                                  "setup.md") if rec.get("plugin_root") else
                     os.path.join(args.checkout, "src", "mokata", "templates", "commands",
                                  "setup.md"))
    with open(setup_md_path, encoding="utf-8") as fh:
        setup_md = fh.read()
    v = grade(rec, expected_lines=expected, setup_md=setup_md,
              read_line=_reader(os.path.join(work, "shop")))
    if rec.get("error"):
        v.failures.insert(0, rec["error"])
    rec["verdict"] = {"ok": v.ok and not rec.get("error"), "failures": v.failures,
                      "notes": v.notes}
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, indent=2, sort_keys=True)
    for n in v.notes:
        print(f"note: {n}", flush=True)
    for f in v.failures:
        print(f"FAIL {f}", flush=True)
    print(("PASS" if rec["verdict"]["ok"] else "FAIL") +
          f" first run · {rec['route']} · {rec['os']} · to tour {rec.get('seconds_to_tour')} s, "
          f"download {rec.get('seconds_download')} s / {rec.get('bytes_download')} B, "
          f"retries {rec['retries']}", flush=True)
    return 0 if rec["verdict"]["ok"] else 1


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    raise SystemExit(main())
