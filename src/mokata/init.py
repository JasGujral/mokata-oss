"""A7 — `mokata init` onboarding.

First-run experience that makes the framework adoptable:
  1. Detect which known tools are actually installed (A3 detection).
  2. Let the user pick a starting profile (minimal / standard / full).
  3. Scaffold a *valid* committed config: .mokata/manifest.json + constitution.md.

The scaffold is a durable write, so it is **human-gated** (P2): init shows exactly
what it will write and which tools it found, then waits for confirmation. `assume_yes`
is the non-interactive escape hatch (CI, scripted setup); `force` is required to
overwrite an existing config (never silently clobber a committed artifact).
"""

from __future__ import annotations

from .prompt import read_yes_no
from . import claims as _claims

import os
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from . import (
    CONSTITUTION_FILENAME,
    MANIFEST_FILENAME,
    MOKATA_DIR,
    __version__,
)
from .atomicfile import atomic_write_text
from .detect import Detector
from .manifest import Manifest
from .profiles import (
    DEFAULT_PROFILE,
    TOOL_CATALOG,
    build_manifest_data,
    profile_names,
)

# A short, prose constitution scaffold. These are governing *articles* (not the
# always-on rules layer, which is capped at 60 lines — G1, a later stage). It is
# committed so it is reviewable (K7) and editable by the team.
DEFAULT_CONSTITUTION = f"""\
# mokata constitution

The governing articles for this project. Committed, reviewable, and editable. mokata
reads this as the standing contract for how work is done here.

## Article 1 — {_claims.GATE_4_TITLE}
{_claims.GATE_4_BODY}

## Article 2 — Where your data goes
{_claims.LOCAL_FIRST}

## Article 3 — Spec before code; prove completeness
No implementation before an approved spec whose acceptance criteria each map to a
test. RED before GREEN. Correctness is demonstrated with evidence, not asserted.

## Article 4 — Degrade, never break
When a wired tool is absent, fall back to a declared alternative. A missing optional
dependency is never a hard failure.

## Article 5 — Review every decision
Every gate decision, tool call, and durable write is auditable. A human can
reconstruct and walk back any choice the system made.
"""

# Committed under .mokata/ so the runtime split is version-controlled (Stage 24D): the
# committed config (manifest, constitution, an exported stack you choose to commit) stays
# at the .mokata/ root; everything transient/runtime lives under temp_local/ and is ignored.
GITIGNORE_FILENAME = ".gitignore"
DEFAULT_GITIGNORE = """\
# mokata keeps all its data under .mokata/. Committed config (manifest.json,
# constitution.md, an exported stack if you choose to commit it, and the shared design
# vault/) lives at this root; everything transient/runtime — pipeline state, resume
# checkpoints, the freshness index, caches, the SQLite memory store, and the audit ledger —
# lives under temp_local/.
temp_local/
"""


@dataclass
class InitPlan:
    root: str
    profile: str
    manifest_data: Dict
    detected: Dict[str, bool]               # tool_id -> present (whole catalog)
    manifest_path: str
    constitution_path: str
    gitignore_path: str
    overwrites: List[str] = field(default_factory=list)
    # F8a — the fourth durable write. `_record_bootstrap` creates the audit ledger (plus its lock
    # and count sidecars) as init's FIRST record, and no plan named it, so the human approved
    # three files and got four paths. Derived from `AuditLedger.from_mokata_dir` — the same
    # factory the write goes through, never a re-spelled path — so a redirect (WT-ROOT sends a
    # worktree's ledger to the main checkout) is shown rather than guessed. Empty when the
    # location cannot be resolved: an unknown location is its own state, not a silent omission.
    audit_dir: str = ""
    # 0.0.29 C1 (#86) — the settings the profile itself switches on (`adoption_modes.
    # PROFILE_SETTINGS`), already IN `manifest_data` and listed in the plan the human approves.
    settings: List[str] = field(default_factory=list)

    def write_files(self) -> List[str]:
        os.makedirs(os.path.join(self.root, MOKATA_DIR), exist_ok=True)
        written: List[str] = []

        # R-MAN — all three scaffold writes are atomic (temp + fsync + os.replace). They are the
        # same crash-window class as the gated manifest writers: `open(..., "w")` truncates first,
        # so a crash mid-scaffold leaves a half-written manifest, which since SIMP.S1 makes the
        # repo REFUSE transport derivation until a human repairs the JSON by hand.
        # Round 3 (H-A): through the one manifest door. `init --force` rebuilds the file but does
        # not own the trusted keys — it keeps them exactly as they are, so it needs no passphrase.
        from .human_acts import keep_trusted, write_manifest
        data = keep_trusted(self.manifest_path, self.manifest_data)
        manifest = Manifest.from_dict(data, self.manifest_path)
        write_manifest(self.manifest_path, manifest.to_json())
        written.append(self.manifest_path)

        # Never overwrite a hand-edited constitution; only scaffold if absent.
        if not os.path.exists(self.constitution_path):
            atomic_write_text(self.constitution_path, DEFAULT_CONSTITUTION, shared=True)
            written.append(self.constitution_path)

        # The committed ignore rule that keeps temp_local/ out of version control (24D).
        # Only scaffold if absent so a hand-edited ignore is never clobbered.
        if not os.path.exists(self.gitignore_path):
            atomic_write_text(self.gitignore_path, DEFAULT_GITIGNORE, shared=True)
            written.append(self.gitignore_path)

        # KB.S1 — leave an audit-ledger record of the bootstrap write (P7: every durable write
        # leaves a record). The BOOTSTRAP ORDERING answer: init runs before any ledger exists, so
        # the ledger's own creation IS its first entry. `from_mokata_dir` makes
        # .mokata/temp_local/audit/ — which the .mokata dir this method just created can now hold —
        # so the record can land the moment the files are on disk. One batched record NAMING the
        # files (never their contents — bootstrap scaffolding, not content review).
        self._record_bootstrap(written)
        return written

    def _record_bootstrap(self, written: List[str]) -> None:
        """Record init's writes on the repo's audit ledger (KB.S1). Best-effort by design: a
        ledger IO failure must never break the bootstrap that just wrote a valid config (the
        `user_prefs`/`record_graph_decline` philosophy — the record is non-fatal). Names paths +
        the profile only; carries no file contents or secrets."""
        try:
            from .govern.ledger import AuditLedger
            mokata_dir = os.path.join(self.root, MOKATA_DIR)
            AuditLedger.from_mokata_dir(mokata_dir).record(
                "setup", action="init", profile=self.profile,
                files=sorted(written), actor="cli")
        except OSError:
            # A ledger record that can't land is non-fatal — the config is already written and
            # valid; worst case one bootstrap goes unrecorded on a broken FS (which would have
            # failed the manifest write first anyway).
            pass


@dataclass
class InitResult:
    written: List[str]
    plan: InitPlan
    aborted: bool = False
    message: str = ""


def plan_init(
    root: str,
    profile: str,
    detector: Optional[Detector] = None,
) -> InitPlan:
    """Build (but do not write) the init plan: detect tools, assemble the manifest."""
    if profile not in profile_names():
        raise ValueError(
            f"unknown profile '{profile}'; choose one of {profile_names()}"
        )
    detector = detector or Detector()

    # Detect the *whole* catalog so the user sees their full environment, even tools a
    # given profile won't wire.
    detected = {tid: detector.is_present(tid, tdef) for tid, tdef in TOOL_CATALOG.items()}

    manifest_data = build_manifest_data(profile, __version__)
    from .adoption_modes import apply_profile_settings
    settings = apply_profile_settings(manifest_data, profile)

    mdir = os.path.join(root, MOKATA_DIR)
    manifest_path = os.path.join(mdir, MANIFEST_FILENAME)
    constitution_path = os.path.join(mdir, CONSTITUTION_FILENAME)
    gitignore_path = os.path.join(mdir, GITIGNORE_FILENAME)

    overwrites = [p for p in (manifest_path, constitution_path) if os.path.exists(p)]

    # F8a — where the bootstrap record lands, asked of the factory that lands it. Degrade-clean:
    # a ledger that cannot be located never blocks a plan, and `render_plan` says so instead of
    # printing a path it does not have.
    try:
        from .govern.ledger import AuditLedger
        # `path_for`, never `from_mokata_dir` — the constructor MAKES the directory, and a plan
        # that brings its own subject into being is not a plan.
        audit_dir = os.path.dirname(AuditLedger.path_for(mdir))
    except OSError:
        # `canonical_mokata_dir` is itself degrade-clean, so only a filesystem failure under it
        # reaches here. NARROW on purpose (D5): a typo in this block must crash the plan, not
        # quietly cost the human the one line naming a write.
        audit_dir = ""

    return InitPlan(
        root=root,
        profile=profile,
        manifest_data=manifest_data,
        detected=detected,
        manifest_path=manifest_path,
        constitution_path=constitution_path,
        gitignore_path=gitignore_path,
        overwrites=overwrites,
        audit_dir=audit_dir,
        settings=settings,
    )


def render_plan(plan: InitPlan) -> str:
    """Human-readable preview of what init will do (the human-gate surface)."""
    from .adoption_modes import setup_command_for
    lines: List[str] = []
    lines.append(f"mokata init — profile '{plan.profile}'")
    lines.append("")
    lines.append("Detected tools in this environment:")
    for tid in sorted(plan.detected):
        mark = "present" if plan.detected[tid] else "absent "
        provides = TOOL_CATALOG[tid]["provides"]
        lines.append(f"  [{mark}] {tid}  ({provides})")
    lines.append("")

    caps = plan.manifest_data.get("capabilities", {})
    if caps:
        lines.append("Capabilities this profile wires (declared fallback order):")
        for need, cap in caps.items():
            chain = " -> ".join(cap["fallback"])
            lines.append(f"  {need}: {chain}")
    else:
        lines.append("Capabilities: none (engine-only profile).")
    lines.append("")

    if plan.settings:
        lines.append("Settings this profile switches on (written into the manifest below):")
        for line in plan.settings:
            lines.append(f"  {line}")
        from .fixes import MODEL_SIZE
        lines.append("  (semantic recall degrades to the hashing floor until mokata[full] is "
                     f"installed; init downloads nothing and builds no index — the {MODEL_SIZE} "
                     f"model is fetched only by `{setup_command_for('full')}`, after you approve "
                     "its plan)")
        lines.append("")
    lines.append("Will write:")
    lines.append(f"  {plan.manifest_path}")
    if not os.path.exists(plan.constitution_path):
        lines.append(f"  {plan.constitution_path}")
    if not os.path.exists(plan.gitignore_path):
        lines.append(f"  {plan.gitignore_path}  (ignores temp_local/)")
    # F8a — init's own bootstrap record. It is a durable write like the three above and belongs
    # in the same list; "(ignores temp_local/)" on the line before was a hint, not a disclosure.
    if plan.audit_dir:
        lines.append(f"  {plan.audit_dir}/  (the audit ledger — init's write is its first "
                     f"record)")
    else:
        lines.append("  (the audit ledger's location could not be resolved here — init will "
                     "still record its own write)")
    if plan.overwrites:
        lines.append("")
        lines.append("WARNING — these already exist and will be overwritten:")
        for p in plan.overwrites:
            lines.append(f"  {p}")
    return "\n".join(lines)


def _default_confirm(prompt: str) -> bool:
    return read_yes_no(prompt)


def init_repo(
    root: str = ".",
    profile: str = DEFAULT_PROFILE,
    assume_yes: bool = False,
    force: bool = False,
    detector: Optional[Detector] = None,
    confirm: Optional[Callable[[str], bool]] = None,
    out: Optional[Callable[[str], None]] = None,
) -> InitResult:
    """Run onboarding end to end. Returns an InitResult; writes only after gating."""
    emit = out or print
    plan = plan_init(root, profile, detector)

    emit(render_plan(plan))

    # Guard a committed artifact: overwriting requires an explicit --force.
    manifest_exists = os.path.exists(plan.manifest_path)
    if manifest_exists and not force:
        return InitResult(
            written=[],
            plan=plan,
            aborted=True,
            message=(
                f"{plan.manifest_path} already exists. Re-run with --force to "
                f"overwrite, or remove it first."
            ),
        )

    # Human-gate the durable write (P2).
    if not assume_yes:
        gate = confirm or _default_confirm
        if not gate("\nWrite this config? [y/N] "):
            return InitResult(
                written=[], plan=plan, aborted=True, message="aborted by user"
            )

    written = plan.write_files()

    # Verify the artifact we just wrote is valid (evidence over claims, P10).
    Manifest.load(plan.manifest_path)

    emit("")
    for path in written:
        emit(f"wrote {path}")
    emit(f"mokata initialized with profile '{plan.profile}'.")
    return InitResult(written=written, plan=plan, message="ok")
