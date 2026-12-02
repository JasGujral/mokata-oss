"""artifact-VAULT write tool — `vault_push`, the gated write half of the design vault.

Domain split out of `mcp/tools_write.py` (PRE-SIMP, release 0.0.15).

⚠⚠ THIS DOCSTRING CALLED ITSELF *"the SIMP.S3 DELETION SET, isolated"* FOR THREE RELEASES AND IT
WAS WRONG — it named this file for deletion at `deprecation.REMOVAL_RELEASE`, and the deletion lane
arrived, and this file SURVIVED (0.0.18 lane D slice 4). What SIMP.S3 removed was the vault
SESSION-TRANSPORT kind; `vault.py` is the Stage 35d design-artifact store, which was never the
channel — the deprecation notice offered a replacement for sessions only, `mokata migrate vault`
moved session bundles only, and nothing on this path ever warned a user it was going. Four CLI
verbs, three MCP read tools, this write tool and `team join --vault` all depend on it.

★ IT IS LEFT HERE AS A CORRECTION RATHER THAN A DELETION because a file that spent three releases
telling every reader it was scheduled for removal is exactly how the gate came to point at a
feature: the lane's acceptance test mapped `vault` → `mokata.vault`, and the only way to satisfy it
as written was to delete a supported command (doc 85 §7h — a stale claim in prose is a claim, and
this one was load-bearing).

35b — the memory BACKUP surface (`memory_export` / `memory_import`) that ALSO lived here has been
re-homed to `tools_memory.py` and survives as the single gated backup-and-restore command.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
from typing import Annotated, Any, Dict, Literal

from .consent import _consent, _gated_write, _policy, _propose, _refused
from .registry import _mokata_dir
from .tool_annotations import Field
from .validation import ValidationError


# vault_push — gated (SI.3): propose-only. A secret in the artifact is blocked even when approved; a
# changed re-push needs `force` (it versions, keeping prior metadata — never a silent clobber). Name,
# file and kind are validated up front (caller faults -> refused); a VaultError that survives that is a
# malformed vault index on disk, a repo fault, so it stays `status: "error"`.
def vault_push(path: Annotated[str, Field(
                   description="Repo root the tool operates on (default: the server's working directory).")] = ".",
               *,
               name: Annotated[str, Field(
                   description="Vault name for the artifact: a simple slug, no path separators.")],
               file: Annotated[str, Field(
                   description="Path to the brainstorm or spec markdown file to push.")],
               kind: Annotated[Literal["", "brainstorm", "spec"], Field(
                   description="Artifact kind; empty infers it from the name and file.")] = "",
               author: Annotated[str, Field(
                   description="Author recorded on the entry; empty records none.")] = "",
               force: Annotated[bool, Field(
                   description="Push a changed artifact as a new version instead of reporting a conflict (default false).")] = False,
               proposal_id: Annotated[str, Field(
                   description="Id of a proposal a human approved with `mokata approve <id>`; omit on the first call.")] = "",
               ) -> Dict[str, Any]:
    """Push a brainstorm or spec markdown file into the team design vault; call it to share a design artifact.

    Reports what would happen and writes nothing until a human approves. A secret in the artifact is
    blocked even when approved. Pushing changed content under an existing name needs `force`, which
    versions it and never overwrites silently.

    Returns: status "proposed" (name, kind, next_version), then "committed" with `version`;
    "unchanged" when identical content is already there; "conflict" when it changed and `force` is off.
    Errors: refused (invalid_input) when `name` is not a simple slug, `file` is missing, or `kind`
    is not allowed; error when the vault index on disk is malformed."""
    from ..vault import ARTIFACT_KINDS, VaultError, _artifact_path, _safe_name, commit_push, plan_push
    try:
        _safe_name(name)
    except VaultError:
        raise ValidationError("name", "must be a simple name with no path separators")
    if not os.path.isfile(file):
        raise ValidationError("file", "must be an existing markdown file")
    if kind and kind not in ARTIFACT_KINDS:
        raise ValidationError("kind", "is not an artifact kind", allowed=list(ARTIFACT_KINDS))
    try:
        plan = plan_push(path, name, file, kind=kind or None, force=force)
    except VaultError as exc:
        return {"status": "error", "message": str(exc)}
    if plan.status == "unchanged":
        return {"status": "unchanged", "committed": False, "name": plan.name,
                "reason": plan.reason()}
    if plan.blocked:
        return {"status": "conflict", "committed": False, "name": plan.name,
                "reason": plan.reason(),
                "hint": "re-call with force=true to version it (nothing is clobbered)"}

    args = {"path": path, "name": plan.name, "kind": plan.kind, "force": force,
            "content": plan.content}
    gate = _consent(path, "vault_push", args, proposal_id)
    if gate.refused:
        return _refused(gate)
    if not gate.granted:
        return _propose(path, "vault_push", args,
                        {"name": plan.name, "kind": plan.kind,
                         "next_version": plan.next_version, "reason": plan.reason()},
                        target=_artifact_path(path, plan.name),
                        summary=f"push '{plan.name}' (v{plan.next_version}) to the team vault",
                        preview=plan.content)
    res = _gated_write(
        _mokata_dir(path), "config", _artifact_path(path, plan.name), plan.content,
        lambda: commit_push(path, plan, author=author).version, gate,
        _policy(path, "vault_push", human_approved=True))
    res["name"] = plan.name
    res["version"] = res.get("result")
    return res


# vault_pull — 0.0.30 D21 (H1): a WRITE tool. With no `dest` it returns the artifact and writes
# nothing; with a `dest` it is a write to a path the caller chose, so it is refused outright when that
# path resolves into `.mokata/` or `.claude/` (no approval lifts it) and is otherwise propose-only,
# like `vault_push`. A VaultError (absent entry, corrupt artifact) is the caller's argument.
def vault_pull(path: Annotated[str, Field(
                   description="Repo root the tool operates on (default: the server's working directory).")] = ".",
               *,
               name: Annotated[str, Field(description="Artifact name, as listed by `vault_list`.")],
               dest: Annotated[str, Field(description="File to also write the markdown to "
                                          "(default: return it only).")] = "",
               proposal_id: Annotated[str, Field(
                   description="Id of a proposal a human approved with `mokata approve <id>`; omit on the first call.")] = "",
               ) -> Dict[str, Any]:
    """Fetch one named design artifact from the vault for review, returning its markdown.

    The stored content hash is verified, so a corrupted artifact is reported rather than served.
    With `dest` it also writes a copy there — a write: it reports what would happen and writes
    nothing until a human approves, and a `dest` inside `.mokata/` or `.claude/` is refused.

    Returns: `status` "ok" with `name`, `kind`, `version`, `author`, `updated_at`, `content`; with
    `dest`, status "proposed" and then "committed".
    Errors: refused (invalid_input) for an empty `name`, one the vault cannot serve, or a protected
    `dest`."""
    from ..human_acts import ProtectedDestination, refuse_protected_dest
    from ..vault import VaultError, vault_pull as _pull
    from .registry import _surface
    if not (name or "").strip():
        raise ValidationError("name", "is required: the artifact name from `vault_list`")
    _surface(path)      # an uninitialized repo is refused with `mokata init`, never an error
    try:
        content, entry = _pull(path, name)
    except VaultError as exc:
        raise ValidationError("name", "names no entry this vault can serve; `vault_list` shows "
                              "the names it has") from exc
    out = {"name": entry.name, "kind": entry.kind, "version": entry.version,
           "author": entry.author, "updated_at": entry.updated_at, "content": content}
    if not dest:
        return {"status": "ok", "dest": None, **out}
    try:
        real = refuse_protected_dest(dest, root=path)
    except ProtectedDestination as exc:
        raise ValidationError("dest", str(exc)) from exc
    args = {"path": path, "name": entry.name, "dest": real, "content_hash": entry.content_hash}
    gate = _consent(path, "vault_pull", args, proposal_id)
    if gate.refused:
        return _refused(gate)
    if not gate.granted:
        return _propose(path, "vault_pull", args, {"name": entry.name, "dest": real},
                        target=real, summary=f"write vault artifact '{entry.name}' to {real}",
                        preview=content)
    try:                                    # D22: refused again AT the write (a link made since)
        res = _gated_write(_mokata_dir(path), "code", real, content,
                           lambda: _pull(path, entry.name, dest=real)[1].version, gate,
                           _policy(path, "vault_pull", human_approved=True))
    except ProtectedDestination as exc:
        raise ValidationError("dest", str(exc)) from exc
    return {**res, "dest": real, **out}
