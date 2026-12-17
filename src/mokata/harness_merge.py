"""Split out of ``mokata.harness_setup`` (0.0.31 X2b2): a pure move, no behaviour change."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from . import MOKATA_DIR
from . import human_acts
from .harness_paths import MCP_SERVER_NAME, MCP_TOOL_PERMISSION
from .plugin_runtime import CLAUDE_CODE_BUILTIN_COMMANDS, MOKATA_COMMAND_MARK, _frontmatter_description
from mokata.harness_setup import MCP_COMMAND, SetupError, _HARNESS_COMMAND_FORMAT, _WRAPPED_KEY, _hooks_dir, _is_mokata_statusline, _load_json, _read_wrap_origin, _statusline_command, _templates_dir, _write_json, resolve_targets, resolved_mcp_command


def _write_or_remove_json(path: Path, data: Dict) -> None:
    """Persist a merged config, or DELETE the file when nothing's left. If stripping mokata's
    entries emptied `data` (`not data`), the file is removed for a byte-clean reversal rather
    than left as an empty `{}` husk. This is safe by construction: any surviving non-mokata key
    keeps `data` non-empty, so the file is written, never deleted — user content is preserved."""
    if data:
        _write_json(path, data)
    else:
        path.unlink(missing_ok=True)


#: Windows script shims — what pyenv-win (and npm-style installers) put on PATH. A `.bat`/`.cmd`
#: always runs through `cmd.exe`, so wiring one into settings.json makes EVERY statusLine refresh,
#: hook and MCP start open a visible cmd window (0.0.25 `WIN-SHIM-WIRED`, reported 2026-10-19).
_WINDOWS_SHIM_EXTS = (".bat", ".cmd")


def is_windows_shim(path: str) -> bool:
    return str(path).lower().endswith(_WINDOWS_SHIM_EXTS)


def _merge_mcp(path: Path, command: str = MCP_COMMAND) -> None:
    # Single source of MCP-merge truth: NEVER clobber other servers or unrelated keys.
    # `command` is a parameter so `mcp install` can opt into the resolved absolute path
    # (see `resolved_mcp_command`) while the default keeps `setup`'s existing behaviour —
    # one merge implementation, no fork that can drift.
    data = _load_json(path)
    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
    servers[MCP_SERVER_NAME] = {"command": command, "args": []}
    data["mcpServers"] = servers
    _write_json(path, data)


def mcp_install(scope: str, root: str = ".", home: Optional[str] = None,
                grant: bool = True) -> Path:
    """Write/repair the Claude Code registration for the bundled mokata MCP server,
    resolving `mokata-mcp` to an absolute path. Reuses the shared `_merge_mcp` (merge-safe,
    idempotent). Returns the registration file path. Same scopes as the `setup` path:
    project → `<root>/.mcp.json`, user → `<home>/.claude.json`.

    With `grant` (default), it ALSO grants Claude Code permission for mokata's MCP tools +
    enables the server in `.claude/settings.json` (the "stuck-loop" fix — see `_merge_grant`),
    so a repair install fixes BOTH the registration and the permission gate. `--no-grant`
    (grant=False) leaves settings.json untouched (for teams that manage permissions)."""
    targets = resolve_targets(scope, root, home, "claude")
    if targets.mcp_path is None:                       # pragma: no cover - claude always auto
        raise SetupError("the claude harness has no auto-wired MCP config path.")
    _merge_mcp(targets.mcp_path, resolved_mcp_command())
    touched = [str(targets.mcp_path)]
    added: List[List[Any]] = []
    if grant and targets.settings_path is not None:
        added = [[str(targets.settings_path), p, v] for p, v in _merge_grant(targets.settings_path)]
        touched.append(str(targets.settings_path))
    # KB.S1 — the repair-install writes .mcp.json / settings.json through `_write_json` too; record
    # it on the repo ledger like the setup flow (P7). 0.0.30 D (FR-5): with what it inserted, so
    # unsetup removes exactly that.
    _record_setup_ledger(root, "mcp_install", touched, scope=scope,
                         **({"added": added} if added else {}))
    return targets.mcp_path


def _is_mokata_hook(entry: Dict) -> bool:
    """True if a hook block is one mokata wired. Matches the Stage-53b `mokata-hook`
    console command AND the legacy hooks-dir path (so unsetup still cleans entries written
    by an older mokata)."""
    hooks_marker = str(_hooks_dir())
    for h in entry.get("hooks", []):
        if not isinstance(h, dict):
            continue
        cmd = str(h.get("command", ""))
        if "mokata-hook" in cmd or hooks_marker in cmd:
            return True
    return False


def _merge_hooks(path: Path, hook_commands: Dict[str, List[Dict[str, str]]]
                 ) -> List[Tuple[str, Any]]:
    """Wire mokata's hook entries into settings.json — MERGE-SAFE and idempotent.

    Per event: drop EVERY prior mokata-wired entry (`_is_mokata_hook`), then append the current
    set fresh. So re-setup / update REFRESHES the wiring (the skills-sync pattern — an old command
    path or a dropped hook can never linger), a hook we ADD lands on the next `setup`, and the
    user's own entries on the same event are never touched. Each entry carries its OWN matcher, so
    the two PreToolUse hooks (secret-guard, gate-guard) can match different tool sets.

    0.0.30 D (FR-5) — returns `(json_path, block)` for each block INSERTED (equal to no block that
    was on the event before), so setup can record what it added and unsetup removes only that."""
    data = _load_json(path)
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
    inserted: List[Tuple[str, Any]] = []

    for event, entries_to_wire in hook_commands.items():
        entries = hooks.get(event)
        if not isinstance(entries, list):
            entries = []
        before = list(entries)
        # Idempotent: drop any prior mokata-wired entry for this event, then add fresh.
        entries = [e for e in entries if not (isinstance(e, dict) and _is_mokata_hook(e))]
        for spec in entries_to_wire:
            hook: Dict = {"type": "command", "command": spec["command"]}
            # HOOK-SHELL-AGNOSTIC — `args` is what makes the hook EXEC form (spawned directly,
            # no shell, no quoting rule, no executable-extension search). It must reach disk or
            # the wiring silently degrades to the shell form that cannot run under PowerShell.
            args = spec.get("args")
            if args is not None:
                hook["args"] = list(args)
            # 0.0.30 C (ST-9) — every hook an explicit timeout; the secret guard fails CLOSED on it.
            for key in ("timeout", "onFailure"):
                if spec.get(key) is not None:
                    hook[key] = spec[key]
            block: Dict = {"hooks": [hook]}
            matcher = spec.get("matcher")
            if matcher:
                block["matcher"] = matcher
            entries.append(block)
            if block not in before:
                inserted.append((f"hooks.{event}", block))
        hooks[event] = entries

    data["hooks"] = hooks
    _write_json(path, data)
    return inserted


def _merge_statusline(path: Path) -> None:
    """Wire mokata's statusLine badge into settings.json — MERGE-SAFE (Stage 54b).

    No existing statusLine -> set ours. A user's own statusLine -> COMPOSE over it (run
    theirs, then mokata's) and stash the original under ``_mokataWrapped`` so unsetup can
    restore it verbatim. Already ours -> refresh, preserving any wrapped original
    (idempotent; never double-wraps)."""
    data = _load_json(path)
    existing = data.get("statusLine")

    wrapped = None
    if isinstance(existing, dict) and _is_mokata_statusline(existing):
        # already mokata's — keep any original we previously composed over
        prev = existing.get(_WRAPPED_KEY)
        wrapped = prev if isinstance(prev, dict) else None
    elif isinstance(existing, dict) and existing.get("command"):
        # a user's own statusLine — compose over it, preserving the original
        wrapped = existing

    # F10 — the wrap value is stamped with the file it came from, and that file is `path`:
    # the SAME one this function is about to write. `_statusline_command` refuses anything
    # else, so "mokata never carries a statusLine command between files" is enforced here
    # rather than asserted next to the `shell=True` three modules away.
    origin = _read_wrap_origin(path, data)
    block: Dict = {"type": "command", "command": _statusline_command(path, origin)}
    if isinstance(wrapped, dict):
        block[_WRAPPED_KEY] = wrapped
    data["statusLine"] = block
    _write_json(path, data)


def _merge_grant(path: Path) -> List[Tuple[str, Any]]:
    """Grant Claude Code permission for mokata's MCP tools + enable the mokata project server
    — MERGE-SAFE (never clobber; dedup arrays). This is the fix for the "MCP tools get stuck"
    hang: without these two keys Claude Code GATES every ``mcp__mokata__*`` call (approval
    loop). Two keys in ``settings.json``:

      * ``enabledMcpjsonServers`` += ``"mokata"`` — surgically trust mokata's project server
        (NOT ``enableAllProjectMcpServers``, which would trust every project's server);
      * ``permissions.allow`` += ``"mcp__mokata__*"`` — unioned into any existing allow list;
      * ``permissions.deny``  += ``human_acts.deny_rules()`` — 0.0.30 TR-1: the human acts (approve,
        gate override, test-run, trusted config keys, the passphrase) refused from the agent before
        they reach mokata's passphrase prompt. Early refusal only; the passphrase is the property.

    Idempotent (re-running converges). 0.0.30 D (FR-5): returns `(json_path, value)` for each entry
    it INSERTED (absent before) — setup records exactly those, and `_strip_grant` removes only
    recorded ones, so a user's identical entry that was there first is never taken."""
    data = _load_json(path)
    inserted: List[Tuple[str, Any]] = []

    enabled = data.get("enabledMcpjsonServers")
    if not isinstance(enabled, list):
        enabled = []
    if MCP_SERVER_NAME not in enabled:
        enabled.append(MCP_SERVER_NAME)
        inserted.append(("enabledMcpjsonServers", MCP_SERVER_NAME))
    data["enabledMcpjsonServers"] = enabled

    perms = data.get("permissions")
    if not isinstance(perms, dict):
        perms = {}
    allow = perms.get("allow")
    if not isinstance(allow, list):
        allow = []
    if MCP_TOOL_PERMISSION not in allow:
        allow.append(MCP_TOOL_PERMISSION)
        inserted.append(("permissions.allow", MCP_TOOL_PERMISSION))
    perms["allow"] = allow
    # 0.0.30 TR-1: the human acts, denied (generated from `human_acts.ACTS`, never typed here).
    deny = perms.get("deny")
    if not isinstance(deny, list):
        deny = []
    for rule in human_acts.deny_rules():
        if rule not in deny:
            deny.append(rule)
            inserted.append(("permissions.deny", rule))
    perms["deny"] = deny
    data["permissions"] = perms

    _write_json(path, data)
    return inserted


#: The JSON list paths the grant row writes values into.
_GRANT_PATHS = ("enabledMcpjsonServers", "permissions.allow", "permissions.deny")


def _grant_candidates(data: Dict) -> List[Tuple[str, Any]]:
    """The grant values present in `data` that mokata COULD have written — used only to LIST them
    when there is no record (`left behind — could not tell yours from mokata's`), never to remove."""
    out: List[Tuple[str, Any]] = []
    enabled = data.get("enabledMcpjsonServers")
    if isinstance(enabled, list) and MCP_SERVER_NAME in enabled:
        out.append(("enabledMcpjsonServers", MCP_SERVER_NAME))
    perms = data.get("permissions")
    if isinstance(perms, dict):
        allow = perms.get("allow")
        if isinstance(allow, list) and MCP_TOOL_PERMISSION in allow:
            out.append(("permissions.allow", MCP_TOOL_PERMISSION))
        deny = perms.get("deny")
        if isinstance(deny, list):
            out += [("permissions.deny", r) for r in human_acts.deny_rules() if r in deny]
    return out


def _hook_candidates(data: Dict) -> List[Tuple[str, Any]]:
    """The hook blocks present in `data` that mokata's mark identifies — LISTED, never removed,
    when there is no record of setup inserting them."""
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return []
    return [(f"hooks.{event}", e) for event, entries in hooks.items() if isinstance(entries, list)
            for e in entries if isinstance(e, dict) and _is_mokata_hook(e)]


def _strip_values(data: Dict, recorded: List[Tuple[str, Any]]) -> bool:
    """Remove each recorded `(json_path, value)` that is STILL PRESENT AND EQUAL — one occurrence
    each — from the list at `json_path`. A list emptied by the removal is dropped, and so is a
    parent object emptied by that (a byte-clean reversal). In place; True when anything changed."""
    changed = False
    for json_path, value in recorded:
        keys = json_path.split(".")
        chain: List[Dict] = [data]
        for k in keys[:-1]:
            nxt = chain[-1].get(k)
            if not isinstance(nxt, dict):
                break
            chain.append(nxt)
        else:
            lst = chain[-1].get(keys[-1])
            if not isinstance(lst, list) or value not in lst:
                continue
            lst.remove(value)
            changed = True
            if lst:
                continue
            chain[-1].pop(keys[-1], None)
            for parent, k in zip(reversed(chain[:-1]), reversed(keys[:-1])):
                if parent.get(k):
                    break
                parent.pop(k, None)
    return changed


def _strip_grant(data: Dict, recorded: List[Tuple[str, Any]]) -> bool:
    """Remove the grant entries setup RECORDED inserting (`_merge_grant`'s return, kept in the setup
    ledger) and only those — never an entry because it matches: a user's own identical
    `mcp__mokata__*` or deny rule that was there first was never recorded, so it stays. Empties
    are dropped for a byte-clean reversal. Returns True if anything changed. In-place on `data`."""
    return _strip_values(data, [(p, v) for p, v in recorded if p in _GRANT_PATHS])


def _strip_hooks(data: Dict, recorded: List[Tuple[str, Any]]) -> bool:
    """Remove the hook blocks setup RECORDED inserting, still present and equal."""
    return _strip_values(data, [(p, v) for p, v in recorded if p.startswith("hooks.")])


def _strip_keys(data: Dict, recorded: List[Tuple[str, Any]]) -> bool:
    """r2 M1 — the KEYED twin of `_strip_values`: remove the key at each recorded dotted
    `json_path` whose value is STILL EQUAL to what setup recorded (`worktree.baseRef`,
    `mcpServers.mokata`), then drop the parent objects that emptied. In place; True when changed."""
    changed = False
    for json_path, value in recorded:
        keys = json_path.split(".")
        chain: List[Dict] = [data]
        for k in keys[:-1]:
            nxt = chain[-1].get(k)
            if not isinstance(nxt, dict):
                break
            chain.append(nxt)
        else:
            if keys[-1] not in chain[-1] or chain[-1][keys[-1]] != value:
                continue
            del chain[-1][keys[-1]]
            changed = True
            for parent, k in zip(reversed(chain[:-1]), reversed(keys[:-1])):
                if parent.get(k):
                    break
                parent.pop(k, None)
    return changed


def _command_names() -> List[str]:
    """The command stems this mokata installs (one per template)."""
    tdir = _templates_dir()
    return sorted(p.stem for p in tdir.glob("*.md")) if tdir.is_dir() else []


def _localized(harness: str, text: str) -> str:
    """The CLI route's command/skill text names each command the way THIS install writes it
    (`/spec`, `/mokata-review`), not the plugin's `/mokata:spec` the user does not have. Decided
    from the set being installed, not the disk, so the expectation `vendored_files` computes is
    the same bytes `apply_setup` writes (a re-run reads as no drift). Claude Code only."""
    if harness != "claude":
        return text
    from .plugin_runtime import localize_commands
    return localize_commands(text, installed=_command_names())


def _command_target_name(harness: str, name: str) -> str:
    """The native filename a `<name>.md` template materializes to for this harness, so setup
    and unsetup agree on exactly which file to write/remove (no residue)."""
    fmt = _HARNESS_COMMAND_FORMAT[harness]
    stem = name[:-3] if name.endswith(".md") else name
    if harness == "claude" and stem in CLAUDE_CODE_BUILTIN_COMMANDS:
        stem = f"mokata-{stem}"
        name = f"{stem}.md"
    if fmt == "prompt.md":
        return f"{stem}.prompt.md"
    if fmt == "toml":
        return f"{stem}.toml"
    return name                          # "md" / "reference" keep the .md filename


def stale_command_files(harness: str, commands_dir: Path, command_files: List[str]) -> List[Path]:
    """Files in `commands_dir` that are mokata's (description starts `mokata ·`) but are NOT among
    the names this mokata writes. Claude Code's markdown commands only; a file whose frontmatter
    cannot be read is left alone. A user's own command is never touched — it carries no mark."""
    if harness != "claude" or not commands_dir.is_dir():
        return []
    current = {_command_target_name(harness, n) for n in command_files}
    return [p for p in sorted(commands_dir.glob("*.md"))
            if p.name not in current and _command_marked(p)]


def _command_marked(p: Path) -> bool:
    """Does this command file carry mokata's mark? The ONE predicate setup's stale prune and
    unsetup's strip share: a markdown command's frontmatter `description:` (codex/copilot/aider
    carry the same text) or a Gemini TOML's `description = "…"` starts with `mokata ·`. Read from
    the description only; a file that cannot be read is not ours."""
    try:
        head = p.read_text(encoding="utf-8", errors="replace")[:2000]
    except OSError:
        return False
    head = head.lstrip("﻿").replace("\r\n", "\n")
    if p.suffix == ".toml":
        return head.split("\n", 1)[0].strip().startswith(f'description = "{MOKATA_COMMAND_MARK}')
    return _frontmatter_description(head).startswith(MOKATA_COMMAND_MARK)


def _marked_commands(commands_dir: Path) -> List[Path]:
    """Every mokata-marked command file in `commands_dir` — by MARK, never by name: a command an
    older release wrote goes, a user's own unmarked file at any name stays. Symlinks are not
    followed (a link is the user's)."""
    if not commands_dir.is_dir() or commands_dir.is_symlink():
        return []
    return [p for p in sorted(commands_dir.iterdir())
            if p.suffix in (".md", ".toml") and not p.is_symlink() and p.is_file()
            and _command_marked(p)]


def _to_gemini_toml(md: str) -> str:
    """A Gemini CLI custom-command TOML from a markdown template: a `description` + the full
    prompt as a multi-line LITERAL string. Deterministic; never escapes wrongly (templates
    carry no triple single-quote)."""
    desc = _frontmatter_description(md).replace("\\", "\\\\").replace('"', '\\"')
    body = md.replace("'''", "’’’") if "'''" in md else md
    return f"description = \"{desc}\"\nprompt = '''\n{body}'''\n"


def _write_command_file(harness: str, src: Path, commands_dir: Path, name: str) -> str:
    """Materialize one command template into the harness's NATIVE command surface (md copy,
    `*.prompt.md`, a Gemini `*.toml`, or a reference copy). Returns the written path. The
    claude/codex path stays a byte-identical `copyfile` (no regression)."""
    from .skills import expand_grounding
    fmt = _HARNESS_COMMAND_FORMAT[harness]
    dst = commands_dir / _command_target_name(harness, name)
    # SK.S2 single-source: expand the grounding MARKER the template carries into the one canonical
    # block at write time, so the materialized command never ships a marker and every command
    # surface derives from `skills.GROUNDING_DISCIPLINE` (no per-template copy to drift).
    content = _localized(harness, expand_grounding(src.read_text(encoding="utf-8")))
    if fmt == "toml":
        dst.write_text(_to_gemini_toml(content), encoding="utf-8")
    else:                                # md / prompt.md / reference all carry the md content
        dst.write_text(content, encoding="utf-8")
    return str(dst)


def _record_setup_ledger(root: str, action: str, files, *, actor: str = "cli",
                         removed=None, **extra) -> None:
    """Record a setup/unsetup durable write on the REPO's audit ledger (KB.S1 / P7: every durable
    write leaves a record). These flows keep their existing bespoke human-at-TTY consent; this adds
    only the record — the raw committers (`_write_json`, `_write_command_file`, `write_skill_files`,
    `prune_orphan_skills`) are recorded here, at the flow that drives them, on the repo ledger.

    Names the touched PATHS only — never their contents (mokata's own scaffolding: command
    templates, SKILL.md, .claude/settings.json, .mcp.json — not user content, so not content
    review). Best-effort: a ledger IO failure never breaks the wiring."""
    try:
        from .govern.ledger import AuditLedger
        mokata_dir = os.path.join(root, MOKATA_DIR)
        rec: Dict = {"action": action,
                     "files": sorted(str(f) for f in files), "actor": actor}
        if removed:
            rec["removed"] = sorted(str(f) for f in removed)
        rec.update(extra)
        AuditLedger.from_mokata_dir(mokata_dir).record("setup", **rec)
    except OSError:
        # Non-fatal (the `user_prefs` philosophy): the wiring is already on disk; a ledger that
        # can't be written on a broken FS never blocks setup/unsetup.
        pass
