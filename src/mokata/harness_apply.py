"""Split out of ``mokata.harness_setup`` (0.0.31 X2b2): a pure move, no behaviour change."""

from __future__ import annotations

from .prompt import read_yes_no
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from .fixes import ROUTE_CLI, ROUTE_PLUGIN
from .init import init_repo
from . import MOKATA_DIR
from .harness_paths import MCP_SERVER_NAME
from .mcp_admin import parity_lines, status_lines
from .plugin_runtime import MOKATA_COMMAND_MARK, _frontmatter_description
from mokata.harness_setup import BASE_REF_KEY, HARNESSES, LOCAL_SETTINGS, MCP_COMMAND, MCP_KEY, SCOPES, SetupError, SetupPlan, Targets, _HARNESS_COMMAND_FORMAT, _HARNESS_MCP_AUTO, _HARNESS_NATIVE_NOTE, _WRAPPED_KEY, _file_key, _is_mokata_mcp_entry, _is_mokata_statusline, _load_json, _mcp_entry, _mcp_kept, _statusline_setting_on, _templates_dir, _was_recorded, plan_setup, recorded_additions, render_setup_plan, resolve_targets, resolved_mcp_command
from mokata.harness_merge import _GRANT_PATHS, _command_target_name, _grant_candidates, _hook_candidates, _localized, _marked_commands, _merge_grant, _merge_hooks, _merge_mcp, _merge_statusline, _record_setup_ledger, _strip_grant, _strip_hooks, _strip_keys, _to_gemini_toml, _write_command_file, _write_or_remove_json, stale_command_files
from mokata.harness_bridge import _merge_ide_bridge, _set_http_gates, _strip_ide_bridge, http_gate_hooks, http_gate_url, ide_bridge_hooks


@dataclass
class _Applied:
    """What one `apply_setup` did, filled by the WIRING rows' `write`s: the paths touched, the
    skills pruned, and every JSON value it INSERTED (`[file, json_path, value]`) — the record
    unsetup removes by (0.0.30 D, FR-5)."""
    emit: Callable[[str], None]
    touched: List[str] = field(default_factory=list)
    pruned: List[str] = field(default_factory=list)
    added: List[List[Any]] = field(default_factory=list)

    def touch(self, path: Any) -> None:
        if str(path) not in self.touched:
            self.touched.append(str(path))


def _write_commands(plan: SetupPlan, a: _Applied) -> None:
    # slash/prompt/workflow commands — materialized in the harness's NATIVE format.
    t = plan.targets
    t.commands_dir.mkdir(parents=True, exist_ok=True)
    for name in plan.command_files:
        a.touch(_write_command_file(plan.harness, _templates_dir() / name, t.commands_dir, name))
    # 0.0.23 — remove mokata's OWN command files that this mokata no longer writes under that
    # name (`review.md` -> `mokata-review.md`, `ide.md` -> `review-window.md`). Without this an
    # upgraded repo kept the old bare `/review` — still shadowed by Claude Code's built-in — beside
    # the new one, and a renamed command lived on under its dead name. Pre-1.0: delete, don't keep.
    for stale in stale_command_files(plan.harness, t.commands_dir, plan.command_files):
        try:
            stale.unlink()
            a.emit(f"  removed stale mokata command {stale.name} (renamed or retired)")
            a.touch(stale)
        except OSError:
            a.emit(f"  ⚠ could not remove stale mokata command {stale} — delete it by hand")


def _write_skills(plan: SetupPlan, a: _Applied) -> None:
    # Agent Skills (claude only) — the model-invocable twin of the commands, rendered from the SAME
    # command templates so the two surfaces can't drift. One dir per skill: <skills_dir>/<name>/SKILL.md.
    t = plan.targets
    if t.skills_dir is None:
        return
    if plan.skill_names:
        from .agent_skills import (copy_skill_references, generate_skill_files,
                                   install_domain_skills, install_shared_layers, write_skill_files)
        # 0.0.29 C1 — localized at write (the plugin's own skills/ tree stays verbatim).
        files = {n: _localized(plan.harness, text) for n, text in
                 generate_skill_files(_templates_dir(), names=tuple(plan.skill_names)).items()}
        for p in write_skill_files(t.skills_dir, files):
            a.touch(p)
        # SK.S2 — deliver each skill's progressive-disclosure references/ from the shipped tree.
        src_skills = _templates_dir().parent.parent / "skills"
        for p in copy_skill_references(src_skills, t.skills_dir, names=tuple(plan.skill_names)):
            a.touch(p)
        # DK.S1 domain skills, copied verbatim (F8a: the PLAN's list) + the SX-5 shared layers.
        doms = install_domain_skills(src_skills, t.skills_dir, names=tuple(plan.domain_skill_names))
        for p in doms + install_shared_layers(src_skills, t.skills_dir):
            a.touch(p)
    # SYNC (Stage 5) — PRUNE any mokata-authored skill dropped from the curated set. Marker-guarded:
    # a user's own skill is NEVER removed; the keep-set holds the pipeline AND the domain skills.
    from .agent_skills import installed_skill_names, prune_orphan_skills
    for p in prune_orphan_skills(t.skills_dir, installed_skill_names()):
        a.touch(p)
        a.pruned.append(str(p))


def _write_mcp(plan: SetupPlan, a: _Applied) -> None:
    # MCP server (auto-registered only where the harness supports it; else manual). Stage 3b.3:
    # claude registers the RESOLVED absolute command (the SAME resolver as `mokata mcp install`).
    t = plan.targets
    if plan.mcp_auto and t.mcp_path is not None:
        command = resolved_mcp_command() if plan.harness == "claude" else MCP_COMMAND
        if _mcp_kept(plan.root, t.mcp_path, command) is not None:
            return                      # r3 M6 — the user's own entry stays (the plan said so)
        before = _mcp_entry(t.mcp_path)
        _merge_mcp(t.mcp_path, command)
        a.touch(t.mcp_path)
        # r2 M1 (FR-5) — RECORDED when setup put the entry there: it was absent, or it was an entry
        # an earlier setup recorded (an upgrade re-resolves the command). A user's own entry that
        # was there first is never recorded, so unsetup never takes it.
        after = _mcp_entry(t.mcp_path)
        if after != before and (before is None
                                or _was_recorded(plan.root, t.mcp_path, MCP_KEY, before)):
            a.added.append([str(t.mcp_path), MCP_KEY, after])


def _write_hooks(plan: SetupPlan, a: _Applied) -> None:
    # hooks (only if the harness supports them — capability-gated in plan_setup); RECORDED.
    t = plan.targets
    if plan.with_hooks and t.settings_path is not None:
        for p, v in _merge_hooks(t.settings_path, plan.hook_commands):
            a.added.append([str(t.settings_path), p, v])
        a.touch(t.settings_path)


def _write_statusline(plan: SetupPlan, a: _Applied) -> None:
    # statusLine badge (Stage 54b) — default-ON (opt-out), merge-safe, claude-only; shares
    # settings.json with the hooks, so `--no-hooks` skips it too.
    t = plan.targets
    if (plan.with_hooks and plan.harness == "claude" and t.settings_path is not None
            and _statusline_setting_on(plan.root)):
        _merge_statusline(t.settings_path)
        a.touch(t.settings_path)


def _write_ide_bridge(plan: SetupPlan, a: _Applied) -> None:
    # ID.S3 — the observe-only http hooks to the IDE bus (opt-in), in the machine-local file.
    t = plan.targets
    if plan.ide_bridge and t.settings_path is not None:
        from .ide.bus import bridge_url, ensure_bridge
        rec = ensure_bridge(str(Path(plan.root).resolve()))
        local = t.settings_path.parent / LOCAL_SETTINGS
        _merge_ide_bridge(local, ide_bridge_hooks(bridge_url(int(rec["port"])), str(rec["token"]),
                                                  root=str(Path(plan.root).resolve())))
        a.touch(local)


def _write_http_gates(plan: SetupPlan, a: _Applied) -> None:
    # U8 — the fail-closed http gate hooks: written when asked for, REMOVED when not.
    t = plan.targets
    if plan.with_hooks and plan.harness == "claude" and plan.scope == "project" \
            and t.settings_path is not None:
        local = t.settings_path.parent / LOCAL_SETTINGS
        wiring = None
        if plan.http_gates:
            from .ide.bus import ensure_bridge
            rec = ensure_bridge(str(Path(plan.root).resolve()))
            wiring = http_gate_hooks(http_gate_url(int(rec["port"])), str(rec["token"]))
        if _set_http_gates(local, wiring):
            a.touch(local)


def _write_worktree(plan: SetupPlan, a: _Applied) -> None:
    # 0.0.26 P31 — Claude Code's native session worktrees (rows shown in the plan). The plugin
    # route writes the same rows through `cli_commands.setup._apply_worktree_settings`.
    t = plan.targets
    if plan.worktree_rows and t.settings_path is not None:
        from .worktree_setup import apply_rows_recorded
        touched, added = apply_rows_recorded(plan.root, t.settings_path)
        for p in touched:
            a.touch(p)
        a.added += [[str(t.settings_path), k, v] for k, v in added]


def _write_grant(plan: SetupPlan, a: _Applied) -> None:
    # MCP tool grant (the "stuck-loop" fix) — default-ON, merge-safe, claude-only, opt out with
    # `--no-grant`; RECORDED.
    t = plan.targets
    if plan.grant and t.settings_path is not None:
        for p, v in _merge_grant(t.settings_path):
            a.added.append([str(t.settings_path), p, v])
        a.touch(t.settings_path)


def apply_setup(plan: SetupPlan, *, assume_yes: bool = False, force: bool = False,
                out: Optional[Callable[[str], None]] = None) -> List[str]:
    """Write everything the plan describes: the init, then every `WIRING` row for this harness on
    the CLI route, in order (`--skills-only`: the vendored rows alone). Returns the touched paths."""
    a = _Applied(emit=out or print)

    # init (reuse the human-gated init; we've already gated the whole setup).
    if plan.needs_init:
        res = init_repo(root=plan.root, profile=plan.profile, assume_yes=True,
                        force=force, out=a.emit)
        if res.aborted:
            raise SetupError(f"init failed: {res.message}")
        a.touched.extend(res.written)

    for row in WIRING:
        if plan.harness not in row.harnesses or ROUTE_CLI not in row.routes:
            continue
        if plan.skills_only and not row.vendored:
            continue
        row.write(plan, a)

    if plan.skills_only:
        # The vendored tier alone. Recorded only where a ledger already exists — refreshing a
        # cloned repo's skills must not create `.mokata/` as a side effect.
        if (Path(plan.root) / MOKATA_DIR).is_dir():
            _record_setup_ledger(plan.root, "setup-skills-only", a.touched, removed=a.pruned,
                                 harness=plan.harness, scope=plan.scope)
        return a.touched

    # KB.S1 — one batched record of the whole apply on the repo ledger (commands, skills, MCP /
    # settings merges, prunes). Names the paths, never their contents — and, 0.0.30 D (FR-5), the
    # JSON values this run INSERTED (`added`), the record unsetup removes by.
    _record_setup_ledger(plan.root, "setup", a.touched, removed=a.pruned,
                         harness=plan.harness, scope=plan.scope, profile=plan.profile,
                         **({"added": a.added} if a.added else {}))
    return a.touched


def _default_confirm(prompt: str) -> bool:
    return read_yes_no(prompt)


@dataclass
class SetupResult:
    touched: List[str]
    plan: SetupPlan
    aborted: bool = False
    message: str = ""


def setup_harness(
    harness: str,
    root: str = ".",
    scope: str = "project",
    profile: str = "standard",
    with_hooks: bool = True,
    assume_yes: bool = False,
    force: bool = False,
    home: Optional[str] = None,
    grant: bool = True,
    confirm: Optional[Callable[[str], bool]] = None,
    out: Optional[Callable[[str], None]] = None,
    ide_bridge: bool = False,
    http_gates: bool = False,
    skills_only: bool = False,
    extra_plan: str = "",
) -> SetupResult:
    """Plan + human-gate + apply the harness wiring end to end. `extra_plan` is what the caller
    will do AFTER the wiring on the same yes (`setup --mode`: the mode's settings, model fetch and
    index builds — 0.0.29 C1 M3), shown in the plan before the human approves."""
    emit = out or print
    plan = plan_setup(harness, root, scope, profile, with_hooks, home, grant=grant,
                      ide_bridge=ide_bridge, http_gates=http_gates, skills_only=skills_only)

    emit(render_setup_plan(plan))
    if extra_plan:
        emit(extra_plan)
    # 0.0.23 B4 — INSTALL-ISOLATED-BY-DEFAULT: name an in-project or shadowed install BEFORE the
    # user confirms, since the hooks about to be wired bind to this install. Silent when healthy.
    from .install_isolation import warnings as _install_warnings
    for _code, _text in _install_warnings(str(root)):
        emit(f"\nwarning [{_code}]: {_text}")

    if not assume_yes:
        gate = confirm or _default_confirm
        if not gate("\nWire this up? [y/N] "):
            return SetupResult(touched=[], plan=plan, aborted=True,
                               message="aborted by user")

    touched = apply_setup(plan, assume_yes=assume_yes, force=force, out=emit)

    if plan.skills_only:
        emit("")
        emit(f"Refreshed {len(touched)} vendored command/skill file(s) for {harness} "
             f"({scope} scope). Restart Claude Code to load them.")
        return SetupResult(touched=touched, plan=plan, message="ok")

    emit("")
    emit(f"mokata is wired into {harness} ({scope} scope).")
    if harness == "claude":
        installed = list(plan.skill_names) + list(plan.domain_skill_names)
        if installed:
            # F8a — the same set the plan showed. A summary that counts one half of what landed
            # is the preview's under-report arriving after the fact.
            emit(f"Installed {len(installed)} Agent Skills "
                 f"({', '.join(installed)}) alongside the /commands — Claude can now "
                 f"auto-engage them, and they show in the Agent Skills list.")
        if plan.grant:
            emit("✓ Granted Claude Code permission for mokata's MCP tools + enabled the "
                 "server.")
        emit("Restart Claude Code, then try /brainstorm or ask it to \"run mokata doctor\".")
        # Stage 3b.3 — CONNECTED verification. Run the SAME `initialize` handshake as
        # `mokata mcp status` and report the result so the user knows the server is actually
        # reachable (not just registered). INFORMATIONAL ONLY: bounded, never raises, and
        # never gates setup success — a broken server prints its specific fix, setup still ok.
        if plan.mcp_auto and plan.targets.mcp_path is not None:
            # D5 — the guard that used to wrap this call was REDUNDANT and has been deleted.
            # `mcp_admin.status_lines` is contractually never-raise ("Never raises"): it catches its
            # own failures and RETURNS them as a "status check skipped (…)" report line. The
            # `except Exception: pass` could therefore only ever have swallowed a bug in this loop,
            # while hiding the very report the call exists to print.
            _connected, lines = status_lines(root=root, home=home)
            emit("")
            for line in lines:
                emit(line)
            # B-VER — version-parity preventive check. CONNECTED above proves the server is
            # REACHABLE; this proves it serves the SAME VERSION as the CLI that just wrote the
            # registration (probing the exact command in the file just written), and sweeps for
            # scope/plugin shadowing. Loud-only: a clean MATCH emits nothing (setup stays
            # byte-identical). Additive + fail-open — the probe NEVER gates setup success.
            for line in parity_lines(root=root, home=home):
                emit(line)
    else:
        emit(f"Native surface: {_HARNESS_NATIVE_NOTE[harness]}.")
        emit(f"Point {harness} at the commands in {plan.targets.commands_dir}.")
        if not plan.mcp_auto:
            emit(f"MCP: register the '{MCP_SERVER_NAME}' server ({MCP_COMMAND}) with "
                 f"{harness} yourself (automated MCP wiring isn't available for it).")
    return SetupResult(touched=touched, plan=plan, message="ok")


def vendored_files(harness: str, targets: Targets) -> Dict[Path, bytes]:
    """Every file the commands + Agent Skills step of `apply_setup` writes, with the bytes THIS
    mokata would write — built from the same generators apply uses (templates + grounding
    expansion, `generate_skill_files`, the shipped references/ and domain-skill trees).
    `tests/test_l2_mok_update.py` pins it to a real apply: after setup there is no drift."""
    from .agent_skills import CURATED_SKILLS, generate_skill_files
    from .domains import shipped_domain_skills
    from .skills import expand_grounding
    out: Dict[Path, bytes] = {}
    tdir = _templates_dir()
    fmt = _HARNESS_COMMAND_FORMAT[harness]
    for src in sorted(tdir.glob("*.md")):
        text = _localized(harness, expand_grounding(src.read_text(encoding="utf-8")))
        if fmt == "toml":
            text = _to_gemini_toml(text)
        out[targets.commands_dir / _command_target_name(harness, src.name)] = text.encode("utf-8")
    if targets.skills_dir is None:
        return out
    for name, text in generate_skill_files(tdir, names=tuple(CURATED_SKILLS)).items():
        out[targets.skills_dir / name / "SKILL.md"] = _localized(harness, text).encode("utf-8")
    src_skills = tdir.parent.parent / "skills"
    trees = [(n, src_skills / n / "references") for n in CURATED_SKILLS] + [("", src_skills / "_shared")]
    trees += [(n, src_skills / n) for n in shipped_domain_skills()
              if (src_skills / n / "SKILL.md").is_file()]
    for _name, tree in trees:
        if not tree.is_dir():
            continue
        for f in sorted(tree.rglob("*")):
            if f.is_file():
                out[targets.skills_dir / f.relative_to(src_skills)] = f.read_bytes()
    return out


def _same_text(a: bytes, b: bytes) -> bool:
    # `write_text` translates newlines on Windows; `copyfile` does not. Compare the text.
    return a.replace(b"\r\n", b"\n") == b.replace(b"\r\n", b"\n")


def vendored_drift(root: str = ".", *, home: Optional[str] = None,
                   harness: str = "claude") -> List[Dict[str, Any]]:
    """Per scope (project, user): is the vendored tier installed there, and does it match THIS
    mokata? File reads only — no spawn, no network; bounded by mokata's own file list.

    `installed` — any mokata command or mokata-authored skill is on disk there.
    `drift`     — counts of `missing` (this mokata writes it, it is absent), `changed` (bytes
                  differ) and `stale` (a mokata file this mokata no longer writes).
    The fix is `mokata setup claude --skills-only` (no Python dependency is involved)."""
    from .agent_skills import find_orphan_skills, installed_skill_names
    reports: List[Dict[str, Any]] = []
    for scope in SCOPES:
        try:
            t = resolve_targets(scope, root, home, harness)
        except (ValueError, OSError):
            continue
        expected = vendored_files(harness, t)
        command_files = sorted(p.name for p in _templates_dir().glob("*.md"))
        stale = stale_command_files(harness, t.commands_dir, command_files)
        stale += find_orphan_skills(t.skills_dir, installed_skill_names())
        present = [p for p in expected if p.is_file()]
        # Installed = one of mokata's command files or skills is there. A user's own same-named
        # file is not ours — command files carry the `mokata ·` mark, skills the skill marker.
        ours = [p for p in present if _is_ours(p)]
        if not ours and not stale:
            reports.append({"scope": scope, "dir": str(t.commands_dir.parent), "installed": False,
                            "drift": False})
            continue
        missing = [p for p in expected if p not in present]
        changed = []
        for p in present:
            try:
                if not _same_text(p.read_bytes(), expected[p]):
                    changed.append(p)
            except OSError:
                changed.append(p)
        n = len(missing) + len(changed) + len(stale)
        parts = [f"{len(x)} {w}" for x, w in ((changed, "differ"), (missing, "missing"),
                                               (stale, "no longer shipped")) if x]
        reports.append({
            "scope": scope, "dir": str(t.commands_dir.parent), "installed": True,
            "drift": bool(n), "missing": len(missing), "changed": len(changed),
            "stale": len(stale),
            "summary": (", ".join(parts) + " — refresh with `mokata setup claude --skills-only"
                        + (" --scope user" if scope == "user" else "") + "`") if n else "match",
            "examples": [str(p) for p in (changed + missing + stale)[:5]],
        })
    return reports


def _is_ours(p: Path) -> bool:
    from .agent_skills import SKILL_MARKER
    try:
        head = p.read_text(encoding="utf-8", errors="replace")[:2000]
    except OSError:
        return False
    if p.name == "SKILL.md":
        return SKILL_MARKER in head
    if p.suffix == ".md" and p.parent.name in ("commands",):
        return _frontmatter_description(head).startswith(MOKATA_COMMAND_MARK)
    return False


@dataclass
class UnsetupPlan:
    harness: str
    scope: str
    targets: Targets
    command_files: List[str]
    has_skills: bool = False          # an Agent Skills surface to remove (claude)
    root: str = "."                   # the project root (where session-worktree rows were written)
    worktree_files: List[str] = field(default_factory=list)   # marked rows unsetup will strip
    # 0.0.30 D (FR-5) — what setup RECORDED inserting, per file (`{file: [(json_path, value)]}`),
    # read from the repo's setup ledger; None when there is no ledger (`mokata reset` ran first),
    # and then no value entry is removed: they are listed (`unresolved`) instead.
    recorded: Optional[Dict[str, List[Tuple[str, Any]]]] = None
    unresolved: List[Tuple[str, str, Any]] = field(default_factory=list)
    route: str = ROUTE_CLI


def _show_value(json_path: str, value: Any) -> str:
    """One entry as a person reads it: a hook block by its command line, anything else as JSON."""
    if isinstance(value, dict):
        parts: List[str] = []
        for h in value.get("hooks", []):
            if isinstance(h, dict):
                parts.append(" ".join([str(h.get("command", ""))]
                                      + [str(x) for x in h.get("args", []) or []]))
        return f"{json_path}: {'; '.join(parts)}"
    return f"{json_path}: {json.dumps(value)}"


class _Unwiring:
    """One unsetup's working state: the JSON documents the rows edit (each loaded once and written
    once, at `flush`), and what was removed, released and left unresolved."""

    def __init__(self, plan: UnsetupPlan) -> None:
        self.plan = plan
        self.t = plan.targets
        self.removed: List[str] = []
        self.released: List[List[Any]] = []
        self.unresolved: List[Tuple[str, str, Any]] = []
        self._docs: Dict[Path, Dict] = {}
        self._dirty: List[Path] = []

    def note(self, path: Any) -> None:
        if str(path) not in self.removed:
            self.removed.append(str(path))

    def doc(self, path: Optional[Path]) -> Optional[Dict]:
        if path is None:
            return None
        if path not in self._docs:
            if not path.exists():
                return None
            self._docs[path] = _load_json(path)
        return self._docs[path]

    def changed(self, path: Path) -> None:
        if path not in self._dirty:
            self._dirty.append(path)

    def strip_recorded(self, path: Optional[Path], owns: Callable[[str], bool],
                       strip: Callable[[Dict, List[Tuple[str, Any]]], bool],
                       candidates: Callable[[Dict], List[Tuple[str, Any]]]) -> None:
        """A VALUE row's strip: remove what setup recorded inserting in `path` that is still
        present and equal, and release those records. With no ledger nothing is removed. Either
        way, what mokata's mark still finds there afterwards — no record says setup added it — is
        LISTED as `unresolved`, never removed and never silently kept."""
        if path is None:
            return
        data = self.doc(path)
        if self.plan.recorded is not None:
            mine = [(p, v) for p, v in self.plan.recorded.get(_file_key(path), []) if owns(p)]
            if data is not None and strip(data, mine):
                self.changed(path)
            self.released += [[str(path), p, v] for p, v in mine]
        if data is not None:
            self.unresolved += [(str(path), p, v) for p, v in candidates(data)]

    def flush(self) -> None:
        for path in self._dirty:
            _write_or_remove_json(path, self._docs[path])
            self.note(path)

    def remove_emptied_dirs(self) -> None:
        """UNWIRE-HARNESS-LEAVES-RESIDUE — the directories the removal emptied. `os.rmdir`, never
        `rmtree`: a directory with ANY content of the user's stays. Claude, project scope only:
        another harness's commands_dir parent is a directory the user owns (copilot's `.github`)."""
        if self.plan.scope != "project" or self.plan.harness != "claude":
            return
        for d in (self.t.commands_dir, self.t.commands_dir.parent):
            try:
                os.rmdir(d)
            except OSError:
                continue            # absent, or not empty: not ours to remove
            self.note(d)


def _strip_commands(u: _Unwiring) -> None:
    # BY MARK, never by name: every mokata-marked command in the dir goes — one an older release
    # wrote included — and a user's own unmarked file at any name stays.
    for p in _marked_commands(u.t.commands_dir):
        p.unlink()
        u.note(p)


def _strip_skills(u: _Unwiring) -> None:
    # keep=() → every mokata-authored (marker-bearing) skill is an orphan here; the same shared,
    # marker-guarded prune setup uses, so a user's own skills survive and no mokata residue is left.
    if u.t.skills_dir is not None and u.t.skills_dir.is_dir():
        from .agent_skills import prune_orphan_skills, remove_shared_layers
        for p in remove_shared_layers(u.t.skills_dir) + prune_orphan_skills(u.t.skills_dir, ()):
            u.note(p)


def _mcp_candidates(data: Dict) -> List[Tuple[str, Any]]:
    """The server entry mokata's shape identifies (it runs `mokata-mcp`) — LISTED, never removed,
    when no record says setup added it."""
    servers = data.get("mcpServers")
    entry = servers.get(MCP_SERVER_NAME) if isinstance(servers, dict) else None
    return [(MCP_KEY, entry)] if _is_mokata_mcp_entry(entry) else []


def _base_ref_candidates(data: Dict) -> List[Tuple[str, Any]]:
    from .worktree_setup import BASE_REF
    wt = data.get("worktree")
    return [(BASE_REF_KEY, BASE_REF)] if isinstance(wt, dict) and \
        wt.get("baseRef") == BASE_REF else []


def _strip_mcp(u: _Unwiring) -> None:
    # r2 M1 (FR-5) — a VALUE row: by the record, never because the entry runs `mokata-mcp`.
    u.strip_recorded(u.t.mcp_path, lambda p: p == MCP_KEY, _strip_keys, _mcp_candidates)


def _strip_hook_row(u: _Unwiring) -> None:
    u.strip_recorded(u.t.settings_path, lambda p: p.startswith("hooks."), _strip_hooks,
                     _hook_candidates)


def _strip_statusline(u: _Unwiring) -> None:
    # BY MARK: restore the user's original (if mokata composed over one), else drop mokata's.
    data = u.doc(u.t.settings_path)
    sl = data.get("statusLine") if data is not None else None
    if isinstance(sl, dict) and _is_mokata_statusline(sl):
        wrapped = sl.get(_WRAPPED_KEY)
        if isinstance(wrapped, dict):
            data["statusLine"] = wrapped
        else:
            data.pop("statusLine", None)
        u.changed(u.t.settings_path)


def _local_settings(t: Targets) -> Optional[Path]:
    return t.settings_path.parent / LOCAL_SETTINGS if t.settings_path is not None else None


def _strip_ide_bridge_row(u: _Unwiring) -> None:
    local = _local_settings(u.t)
    if local is not None and _strip_ide_bridge(local):
        u.note(local)


def _strip_http_gates_row(u: _Unwiring) -> None:
    local = _local_settings(u.t)
    if local is not None and _set_http_gates(local, None):
        u.note(local)


def _strip_worktree(u: _Unwiring) -> None:
    # The marked `.worktreeinclude` / `.gitignore` rows (by their marks), and `worktree.baseRef`.
    if u.plan.scope != "project":
        return
    from .worktree_setup import strip_rows
    for p in strip_rows(u.plan.root):
        u.note(p)
    # r2 M1 (FR-5) — `worktree.baseRef` is a VALUE: removed only because setup recorded adding it
    u.strip_recorded(u.t.settings_path, lambda p: p == BASE_REF_KEY, _strip_keys,
                     _base_ref_candidates)


def _strip_grant_row(u: _Unwiring) -> None:
    u.strip_recorded(u.t.settings_path, lambda p: p in _GRANT_PATHS, _strip_grant,
                     _grant_candidates)


def _recorded_lines(plan: UnsetupPlan, path: Optional[Path], owns: Callable[[str], bool],
                    what: str) -> List[str]:
    if path is None or plan.recorded is None:
        return []
    mine = [(p, v) for p, v in plan.recorded.get(_file_key(path), []) if owns(p)]
    if not mine:
        return []
    return [f"  {what} in {path} — the {len(mine)} entr{'y' if len(mine) == 1 else 'ies'} "
            f"setup recorded adding (your own entries kept, identical ones included):"] + \
           [f"    {_show_value(p, v)}" for p, v in mine]


def _say_commands(plan: UnsetupPlan) -> List[str]:
    return [f"  every mokata-marked command in {plan.targets.commands_dir} (older releases' too; "
            f"your unmarked files are left untouched)"]


def _say_skills(plan: UnsetupPlan) -> List[str]:
    t = plan.targets
    if not (plan.has_skills and t.skills_dir is not None):
        return []
    return [f"  mokata Agent Skills in {t.skills_dir} (only mokata's own SKILL.md; your other "
            f"skills are left untouched)"]


def _say_mcp(plan: UnsetupPlan) -> List[str]:
    return _recorded_lines(plan, plan.targets.mcp_path, lambda p: p == MCP_KEY,
                           f"the '{MCP_SERVER_NAME}' MCP server entry")


def _say_hooks(plan: UnsetupPlan) -> List[str]:
    return _recorded_lines(plan, plan.targets.settings_path, lambda p: p.startswith("hooks."),
                           "mokata hook entries")


def _say_statusline(plan: UnsetupPlan) -> List[str]:
    t = plan.targets
    if t.settings_path is None:
        return []
    return [f"  the mokata statusLine badge in {t.settings_path} (any composed-over statusLine "
            f"is restored)"]


def _say_ide_bridge(plan: UnsetupPlan) -> List[str]:
    local = _local_settings(plan.targets)
    if local is None:
        return []
    return [f"  the IDE live-bridge http hooks in {local} (if wired; your own entries kept)"]


def _say_http_gates(plan: UnsetupPlan) -> List[str]:
    local = _local_settings(plan.targets)
    if local is None or plan.scope != "project":
        return []
    return [f"  the fail-closed http gate hooks in {local} (if wired; your own entries kept)"]


def _say_worktree(plan: UnsetupPlan) -> List[str]:
    lines = [f"  the session-worktree lines mokata marked in {wf} (the file goes too if nothing of "
             f"yours is in it; unmarked lines are never touched)" for wf in plan.worktree_files]
    if plan.scope == "project":
        lines += _recorded_lines(plan, plan.targets.settings_path, lambda p: p == BASE_REF_KEY,
                                 "worktree.baseRef")
    return lines


def _say_grant(plan: UnsetupPlan) -> List[str]:
    return _recorded_lines(plan, plan.targets.settings_path, lambda p: p in _GRANT_PATHS,
                           "the mokata MCP tool grant")


def _settings_target(t: Targets, root: str) -> List[Path]:
    return [t.settings_path] if t.settings_path is not None else []


def _local_target(t: Targets, root: str) -> List[Path]:
    local = _local_settings(t)
    return [local] if local is not None else []


@dataclass(frozen=True)
class WiringRow:
    """One thing setup wires, with the write that puts it there and the strip that takes it back.

    `target(targets, root)` names the paths the row writes; `write(plan, applied)` is setup's step;
    `strip(unwiring)` is unsetup's. File rows strip by mokata's MARK; value rows (JSON entries a
    user may also have) strip only what setup RECORDED inserting. `routes` / `harnesses` say where
    setup writes the row; `describe(plan)` is the row's lines in the unsetup plan; `vendored` rows
    are the `--skills-only` tier. A row without a strip cannot be built (0.0.30 D, FR-5)."""
    id: str
    target: Callable[[Targets, str], List[Path]]
    write: Callable[[SetupPlan, "_Applied"], None]
    strip: Callable[[_Unwiring], None]
    routes: Tuple[str, ...]
    harnesses: Tuple[str, ...]
    describe: Callable[[UnsetupPlan], List[str]]
    vendored: bool = False

    def __post_init__(self) -> None:
        for name in ("target", "write", "strip", "describe"):
            if not callable(getattr(self, name)):
                raise TypeError(f"WiringRow {self.id!r}: `{name}` must be callable — a row setup "
                                f"writes that unsetup cannot take back is residue by design")
        if not self.routes or not self.harnesses:
            raise TypeError(f"WiringRow {self.id!r}: routes and harnesses must be named")


_CLAUDE = ("claude",)


_MCP_AUTO_HARNESSES = tuple(h for h in HARNESSES if _HARNESS_MCP_AUTO[h])


#: Everything setup wires, in apply order. `apply_setup`, `apply_unsetup` and `render_unsetup_plan`
#: iterate THIS; there is no second list. `test_d_unsetup_derived.BothDirections` reds on a row
#: with no strip and on a path setup writes that no row owns.
WIRING: Tuple[WiringRow, ...] = (
    WiringRow("commands", lambda t, r: [t.commands_dir], _write_commands, _strip_commands,
              (ROUTE_CLI,), HARNESSES, _say_commands, vendored=True),
    WiringRow("skills", lambda t, r: [t.skills_dir] if t.skills_dir is not None else [],
              _write_skills, _strip_skills, (ROUTE_CLI,), _CLAUDE, _say_skills, vendored=True),
    WiringRow("mcp", lambda t, r: [t.mcp_path] if t.mcp_path is not None else [], _write_mcp,
              _strip_mcp, (ROUTE_CLI,), _MCP_AUTO_HARNESSES, _say_mcp),
    WiringRow("hooks", _settings_target, _write_hooks, _strip_hook_row, (ROUTE_CLI,), _CLAUDE,
              _say_hooks),
    WiringRow("statusline", _settings_target, _write_statusline, _strip_statusline, (ROUTE_CLI,),
              _CLAUDE, _say_statusline),
    WiringRow("ide-bridge", _local_target, _write_ide_bridge, _strip_ide_bridge_row, (ROUTE_CLI,),
              _CLAUDE, _say_ide_bridge),
    WiringRow("http-gates", _local_target, _write_http_gates, _strip_http_gates_row, (ROUTE_CLI,),
              _CLAUDE, _say_http_gates),
    WiringRow("worktree",
              lambda t, r: _settings_target(t, r) + [Path(r).resolve() / ".worktreeinclude",
                                                      Path(r).resolve() / ".gitignore"],
              _write_worktree, _strip_worktree, (ROUTE_CLI, ROUTE_PLUGIN), _CLAUDE, _say_worktree),
    WiringRow("grant", _settings_target, _write_grant, _strip_grant_row, (ROUTE_CLI,), _CLAUDE,
              _say_grant),
)


#: The value rows' candidate finders per file, for the plan's listing (`plan.unresolved`).
_VALUE_CANDIDATES = (_hook_candidates, _grant_candidates, _base_ref_candidates)


_MCP_CANDIDATES = (_mcp_candidates,)


def plan_unsetup(harness: str, root: str = ".", scope: str = "project",
                 home: Optional[str] = None, route: Optional[str] = None) -> UnsetupPlan:
    if harness not in HARNESSES:
        raise ValueError(f"unknown harness '{harness}'; choose one of {HARNESSES}")
    from .fixes import route_of
    targets = resolve_targets(scope, root, home, harness)
    tdir = _templates_dir()
    command_files = sorted(p.name for p in tdir.glob("*.md")) if tdir.is_dir() else []
    worktree_files: List[str] = []
    if harness == "claude" and scope == "project":
        from .worktree_setup import strip_rows
        worktree_files = strip_rows(root, apply=False)
    recorded = recorded_additions(root)
    unresolved: List[Tuple[str, str, Any]] = []
    # The preview of `_Unwiring.strip_recorded`'s listing: what mokata's shape finds that no live
    # record covers (everything it finds, when the ledger is gone).
    files = [(targets.mcp_path, _MCP_CANDIDATES)]
    if harness == "claude":
        settings_finders = _VALUE_CANDIDATES if scope == "project" else \
            (_hook_candidates, _grant_candidates)
        files.insert(0, (targets.settings_path, settings_finders))
    for path, finders in files:
        if path is None or not path.exists():
            continue
        data = _load_json(path)
        mine = {(p, json.dumps(v, sort_keys=True))
                for p, v in (recorded or {}).get(_file_key(path), [])}
        unresolved += [(str(path), p, v) for find in finders for p, v in find(data)
                       if (p, json.dumps(v, sort_keys=True)) not in mine]
    return UnsetupPlan(harness=harness, scope=scope, targets=targets,
                       command_files=command_files,
                       has_skills=targets.skills_dir is not None,
                       root=root, worktree_files=worktree_files, recorded=recorded,
                       unresolved=unresolved, route=route or route_of())


def render_unsetup_plan(plan: UnsetupPlan) -> str:
    t = plan.targets
    lines = [f"mokata unsetup {plan.harness} — scope '{plan.scope}'", ""]
    lines.append("Will remove:")
    for row in WIRING:
        if plan.harness in row.harnesses:
            lines.extend(row.describe(plan))
    if plan.harness == "claude" and plan.scope == "project":
        lines.append(f"  the emptied {t.commands_dir} and {t.commands_dir.parent} directories "
                     f"(only when nothing of yours is left in them)")
    if plan.unresolved:
        lines.append("")
        lines.append("Will NOT remove — no record says setup added these, so mokata could not tell "
                     "yours from mokata's" + (" (the setup ledger is gone; `mokata reset` ran "
                                              "first?):" if plan.recorded is None else ":"))
        lines += [f"  {f}: {_show_value(p, v)}" for f, p, v in plan.unresolved]
    lines.append("")
    lines.append("Left behind (sized, with one command each, after the removal): .mokata/ "
                 "(`mokata reset`), the code graph, the model cache and mokata itself.")
    return "\n".join(lines)


def apply_unsetup(plan: UnsetupPlan) -> List[str]:
    """Strip every `WIRING` row for this harness — whatever route wrote it — then write each edited
    JSON file once, then remove the directories that emptied. Returns the removed paths."""
    return _unwire(plan).removed


def _unwire(plan: UnsetupPlan) -> _Unwiring:
    u = _Unwiring(plan)
    for row in WIRING:
        if plan.harness in row.harnesses:
            row.strip(u)
    u.flush()
    u.remove_emptied_dirs()
    return u


#: Progress cadence of the size walk (files between two progress lines). A cadence, not a cap.
PROGRESS_EVERY = 10_000


def measure_tree(path: str, *, progress: Optional[Callable[[int, int], None]] = None,
                 every: int = PROGRESS_EVERY) -> Tuple[int, int]:
    """`(files, bytes)` under `path` from ONE `os.scandir` walk — no cap, no timeout, symlinks
    counted as entries and never followed. `progress(files, bytes)` every `every` files, so a
    million-file store is visibly being sized. A file is `(1, its size)`."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0, 0
    if not os.path.isdir(path) or os.path.islink(path):
        return 1, st.st_size
    files = size = 0
    stack = [path]
    while stack:
        try:
            it = os.scandir(stack.pop())
        except OSError:
            continue
        with it:
            for entry in it:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                        continue
                    size += entry.stat(follow_symlinks=False).st_size
                except OSError:
                    pass
                files += 1
                if progress is not None and files % every == 0:
                    progress(files, size)
    return files, size


def _human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"                                    # pragma: no cover - loop returns


@dataclass(frozen=True)
class LeftBehind:
    """One thing unsetup did not remove: where, how big (one walk), and the ONE command that does."""
    what: str
    path: str
    files: int
    size: int
    command: str
    then: str = ""          # the plugin route's second step (D4), after `command`

    def line(self) -> str:
        step = f"`{self.command}`" + (f", then `{self.then}`" if self.then else "")
        return (f"  {self.what}: {self.path} — ≈{_human_size(self.size)}, {self.files} "
                f"file{'' if self.files == 1 else 's'} — {step}")


def _model_cache_dir() -> Optional[str]:
    """The semantic model's cache directory (the hub's whole `models--…` dir, blobs included), or
    None when it is not on this machine. Offline; no network."""
    from .memory.embed import MODEL2VEC_MODEL, cached_model_dir
    snap = cached_model_dir(MODEL2VEC_MODEL)
    if not snap:
        return None
    repo = os.path.dirname(os.path.dirname(snap))
    return repo if os.path.basename(repo).startswith("models--") else snap


def _remove_command(path: str) -> str:
    from .install_route import quote_arg
    if os.name == "nt":
        return f"Remove-Item -Recurse -Force {quote_arg(path)}"
    return f"rm -rf {quote_arg(path)}"


def _uninstall_command(prefix: str) -> str:
    from .install_route import PIPX, UV_PIP, UV_TOOL, detect_installer, quote_arg
    kind = detect_installer(prefix)
    if kind == UV_TOOL:
        return "uv tool uninstall mokata"
    if kind == PIPX:
        return "pipx uninstall mokata"
    if kind == UV_PIP:
        return f"uv pip uninstall --python {quote_arg(prefix)} mokata"
    # PIP, and NO_INSTALLER too (r2 L8): the env's own pip removes mokata and only mokata. A
    # recursive delete of the environment mokata runs from is never the offered command.
    from .fs_identity import same_entry
    exe = sys.executable if same_entry(prefix, sys.prefix) else \
        os.path.join(prefix, "Scripts" if os.name == "nt" else "bin", "python")
    return f"{quote_arg(exe)} -m pip uninstall mokata"


def _stderr_progress(what: str) -> Callable[[int, int], None]:
    def say(files: int, size: int) -> None:
        print(f"  sizing {what}: {files} files, ≈{_human_size(size)} so far…", file=sys.stderr,
              flush=True)
    return say


def left_behind(root: str, *, home: Optional[str] = None, route: str = ROUTE_CLI,
                env_prefix: Optional[str] = None) -> List[LeftBehind]:
    """What unsetup leaves on this machine, each sized by one walk (progress on stderr at scale)
    with the one command that removes it. Only what exists is listed."""
    from .plugin_cache import _cache_path
    from .plugin_runtime import plugin_data_dir
    items: List[LeftBehind] = []

    def add(what: str, path: Optional[str], command: str, then: str = "") -> None:
        if not path or not os.path.lexists(path):
            return
        files, size = measure_tree(path, progress=_stderr_progress(what))
        items.append(LeftBehind(what, path, files, size, command, then))

    r = Path(root).resolve()
    add(".mokata/ (this repo's memory, config and audit ledger)", str(r / MOKATA_DIR),
        "mokata reset")
    crg = str(r / ".code-review-graph")
    add(".code-review-graph/ (the code graph)", crg, _remove_command(crg))
    model = _model_cache_dir()
    add("the semantic model cache", model, _remove_command(model or ""))
    prefix = env_prefix or sys.prefix
    if route == ROUTE_PLUGIN:
        # D4 — the plugin is Claude Code's to remove; its pinned env lives in uv's cache.
        add("the mokata plugin and its pinned env", prefix,
            "/plugin uninstall mokata@mostack", then="uv cache clean mokata")
    else:
        add("mokata itself (its tool env)", prefix, _uninstall_command(prefix))
    pointer = _cache_path(home)
    add("~/.mokata/plugin-root (the plugin's location pointer)", pointer, _remove_command(pointer))
    data = plugin_data_dir()
    add("the plugin data dir", data, _remove_command(data or ""))
    return items


def render_left_behind(items: List[LeftBehind],
                       unresolved: List[Tuple[str, str, Any]]) -> List[str]:
    lines: List[str] = []
    if unresolved:
        by_file: Dict[str, List[str]] = {}
        for f, p, v in unresolved:
            by_file.setdefault(f, []).append(_show_value(p, v))
        lines.append("")
        lines.append("left behind — could not tell yours from mokata's: "
                     + "; ".join(f"{f} ({len(v)} entr{'y' if len(v) == 1 else 'ies'})"
                                 for f, v in by_file.items()))
        for f, shown in by_file.items():
            lines += [f"    {s}" for s in shown]
        lines.append("  No record says setup added these: delete the ones you did not add "
                     "yourself.")
    if items:
        lines.append("")
        lines.append("Left behind — each is yours to keep or remove:")
        lines += [i.line() for i in items]
    return lines


@dataclass
class UnsetupResult:
    removed: List[str]
    plan: UnsetupPlan
    aborted: bool = False
    message: str = ""
    left_behind: List[LeftBehind] = field(default_factory=list)
    unresolved: List[Tuple[str, str, Any]] = field(default_factory=list)


def unsetup_harness(
    harness: str,
    root: str = ".",
    scope: str = "project",
    assume_yes: bool = False,
    home: Optional[str] = None,
    confirm: Optional[Callable[[str], bool]] = None,
    out: Optional[Callable[[str], None]] = None,
    route: Optional[str] = None,
    env_prefix: Optional[str] = None,
) -> UnsetupResult:
    emit = out or print
    plan = plan_unsetup(harness, root, scope, home, route=route)
    emit(render_unsetup_plan(plan))
    if not assume_yes:
        gate = confirm or _default_confirm
        if not gate("\nRemove this wiring? [y/N] "):
            return UnsetupResult(removed=[], plan=plan, aborted=True,
                                 message="aborted by user")
    u = _unwire(plan)
    # KB.S1 — record the unsetup removal on the repo ledger (P7), with the setup records it
    # RELEASED (FR-5: a later unsetup never acts on them again). Only where the store still exists:
    # an unsetup after `mokata reset` must not bring `.mokata/` back to record itself.
    from .repo_identity import canonical_mokata_dir
    if os.path.isdir(canonical_mokata_dir(os.path.join(root, MOKATA_DIR))):
        _record_setup_ledger(root, "unsetup", [], removed=u.removed, actor="cli",
                             harness=harness, scope=scope,
                             **({"released": u.released} if u.released else {}))
    items = left_behind(root, home=home, route=plan.route, env_prefix=env_prefix)
    emit("")
    emit(f"removed mokata wiring for {harness} ({scope} scope).")
    for line in render_left_behind(items, u.unresolved):
        emit(line)
    return UnsetupResult(removed=u.removed, plan=plan, message="ok", left_behind=items,
                         unresolved=u.unresolved)
