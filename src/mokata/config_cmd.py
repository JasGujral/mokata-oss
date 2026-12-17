"""`mokata config get/set` — read and update the committed manifest (Stage 24A).

So users set backend parameters (a custom SQLite path, a Postgres
`dsn_env`) without hand-editing JSON. `get` is read-only. `set` is **human-gated** (P2):
it previews the old→new change, runs it through the one `WriteGate` — which **secret-scans
the whole resulting manifest** (an inline DSN/credential is a hard block, since the
manifest is committed) — then writes only on explicit approval. The new manifest is
schema-validated before the gate so a bad edit is refused, not committed.
"""

from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional, Tuple

from . import MANIFEST_FILENAME, MOKATA_DIR
from . import schema
from .govern.gate import WriteGate, WriteRequest
from .govern.secrets import Finding
from .govern.secrets_scan import scan
from .manifest import Manifest, ManifestError
from .errors import MokataError

_MISSING = object()


class ConfigCommandError(MokataError):
    """Raised when the manifest can't be read for a config operation."""


def _manifest_path(root: str) -> str:
    return os.path.join(root, MOKATA_DIR, MANIFEST_FILENAME)


def _load_data(root: str) -> dict:
    path = _manifest_path(root)
    if not os.path.exists(path):
        raise ConfigCommandError(
            f"mokata is not initialized in '{os.path.abspath(root)}' "
            f"(no {MOKATA_DIR}/{MANIFEST_FILENAME}). Run `mokata init` first."
        )
    try:
        Manifest.load(path)  # fail loud on a structurally broken manifest
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (ManifestError, json.JSONDecodeError, OSError) as exc:
        raise ConfigCommandError(str(exc)) from exc


def key_parts(key: str) -> List[str]:
    """THE parts a dotted key writes: split on '.', each part stripped, empty parts dropped.

    0.0.30 TR-1 round 2 (H1): the ONE spelling rule. The write (`_split`) and the trust check
    (`human_acts.is_trusted_key`, used by the CLI, the wizard, `config_set` and hook lane 0) both read
    a key through this, so no spelling (`settings..python`, ` settings.python`, `.settings.python`)
    can write a trusted path while the check reads it as another."""
    return [p.strip() for p in (key or "").split(".") if p.strip()]


def _split(key: str) -> List[str]:
    parts = key_parts(key)
    if not parts:
        raise ConfigCommandError("config key must be a non-empty dotted path")
    return parts


def _get(data: Any, key: str, default: Any = None) -> Any:
    cur = data
    for part in _split(key):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return default
    return cur


def _set(data: dict, key: str, value: Any) -> None:
    parts = _split(key)
    cur = data
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value


def coerce(raw: str) -> Any:
    """Best-effort scalar typing: JSON (true/false/numbers/objects) when it parses,
    otherwise the literal string (so a filesystem path stays a path)."""
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return raw


# ------------------------------------------------------------------------------- get
def config_get(root: str, key: str) -> Tuple[bool, Any]:
    """Return (found, value) for a dotted key in the committed manifest."""
    data = _load_data(root)
    val = _get(data, key, _MISSING)
    return (False, None) if val is _MISSING else (True, val)


# ------------------------------------------------------------------------------- set
@dataclass
class ConfigSetResult:
    committed: bool
    aborted: bool
    message: str
    key: str = ""
    old: Any = None
    new: Any = None
    findings: List[Finding] = field(default_factory=list)


def config_set(
    root: str,
    key: str,
    raw_value: str,
    *,
    assume_yes: bool = False,
    policy: Any = None,
    confirm: Optional[Callable[[str], bool]] = None,
    out: Optional[Callable[[str], None]] = None,
    ledger: Any = None,
    person_verified: bool = False,
) -> ConfigSetResult:
    """Preview + human-gate a single dotted-key edit to the manifest, then write it.

    0.0.30 TR-1: a key the gates or the test runner TRUST (`human_acts.GATE_TRUSTED_KEYS`, or a
    parent that replaces one) commits only when the person's approval passphrase was verified for
    THIS change (`person_verified`, by the CLI/wizard) or the change is an approved MCP proposal
    (`policy`, whose approval needed the passphrase). `--yes`/`assume_yes` never answers it."""
    emit = out or print
    # Round 2 (H1): every check below reads the key as the write will — its canonical spelling.
    key = ".".join(key_parts(key)) or key
    data = _load_data(root)
    value = coerce(raw_value)

    old = _get(data, key, _MISSING)
    proposed = copy.deepcopy(data)
    _set(proposed, key, value)
    new_text = json.dumps(proposed, indent=2, sort_keys=False) + "\n"
    path = _manifest_path(root)
    _old = None if old is _MISSING else old

    # Security FIRST: a secret in the committed manifest (e.g. an inline DSN) is a hard
    # block, ahead of structural checks — it must be caught even if the edit is also
    # structurally invalid. Use an env-var reference (config.dsn_env) instead.
    findings = scan(text=new_text, path=path)
    if findings:
        emit("mokata config set blocked — secret detected in the manifest "
             "(reference an env var instead, e.g. config.dsn_env):")
        for f in findings:
            emit(f"  [{f.layer}/{f.kind}] {f.detail}")
        return ConfigSetResult(False, True, "blocked: secret detected", key=key,
                               old=_old, new=value, findings=findings)

    # Then refuse a structurally bad edit before gating.
    errors = schema.validate_manifest(proposed)
    if errors:
        msg = "config set rejected — the change would make the manifest invalid:\n  - " \
            + "\n  - ".join(errors)
        emit(msg)
        return ConfigSetResult(False, True, msg, key=key, old=_old, new=value)

    # R6 (0.0.26) — a model tier is governed, not free text: an unknown role or tier, or a tier
    # below a role's floor (reviewers: sonnet; the final review: opus), is refused here.
    if key == "settings.models" or key.startswith("settings.models."):
        from .model_tiers import settings_problems
        problems = settings_problems(_get(proposed, "settings.models"))
        if problems:
            msg = "config set rejected — " + "; ".join(problems)
            emit(msg)
            return ConfigSetResult(False, True, msg, key=key, old=_old, new=value)

    # WATCH-FOLD — settings.ux.progress is an enum (where `mokata watch` shows the run). A value
    # outside it is refused here, naming the set; it is never stored to be guessed at later.
    if key in ("settings", "settings.ux", "settings.ux.progress"):
        from .progress import UX_PROGRESS_VALUES
        tier = _get(proposed, "settings.ux.progress", _MISSING)
        if tier is not _MISSING and tier not in UX_PROGRESS_VALUES:
            msg = (f"config set rejected — settings.ux.progress={json.dumps(tier)} is not a tier; "
                   f"it is one of {' | '.join(UX_PROGRESS_VALUES)}")
            emit(msg)
            return ConfigSetResult(False, True, msg, key=key, old=_old, new=value)

    shown_old = "(unset)" if old is _MISSING else json.dumps(old)
    emit(f"mokata config set {key}: {shown_old} -> {json.dumps(value)}")

    # 0.0.30 TR-1 — checked AFTER the preview so an MCP proposal still carries old -> new for the
    # person to read; a preview (a confirm that answers no) is not told it was refused.
    from .govern.trust import policy_approved as _approved
    from .human_acts import is_trusted_key, trusted_changes, write_manifest
    person = bool(person_verified or _approved(policy))
    if (is_trusted_key(key) or trusted_changes(data, proposed)) and not person:
        msg = (f"config set refused — `{key}` is a setting mokata's gates or test runner trust; "
               f"changing it needs your approval passphrase. Run `mokata config set {key} <value>` "
               f"in your own terminal, or have the agent propose it through the MCP `config_set` "
               f"tool and approve it with `mokata approve <id>`.")
        if assume_yes or confirm is None:
            emit(msg)
        return ConfigSetResult(False, True, msg, key=key, old=_old, new=value)

    def _commit() -> None:
        write_manifest(path, new_text, person_verified=person)   # the one manifest door (R-MAN)

    from .govern.trust import (CLI_SURFACE, policy_approved, policy_surface, policy_tool,
                               policy_trust)
    gate = WriteGate(ledger=ledger, trust=policy_trust(policy))
    # The gate secret-scans the whole new manifest: an inline DSN/credential is blocked.
    outcome = gate.submit(
        WriteRequest(kind="config", target=path, content=new_text,
                     tool=policy_tool(policy, "config_set"),
                     surface=policy_surface(policy, CLI_SURFACE)),
        commit=_commit, confirm=confirm, assume_yes=assume_yes,
        human_approved=policy_approved(policy))

    return ConfigSetResult(
        committed=outcome.committed,
        aborted=outcome.aborted,
        message=outcome.reason,
        key=key,
        old=_old,
        new=value,
        findings=outcome.findings,
    )
