"""The MCP SDK seam: which SDK this is (`sdk_state` / `classify_sdk`), mokata's FastMCP with its front door, and
`build_server` — every registered tool added to one server.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `mcp/server.py` (0.0.32 SPLIT).
"""

from __future__ import annotations

import re
import sys
from typing import Any, Dict, Optional
from ..axi_out import with_remedy
from .registry import SERVER_NAME, TOOLS
from .validation import ValidationError, refusal, validate_call
from . import tiers
from .calls import _install_delivery_hook, _offloop, _serve

# ======================================================================================
# MCP-SDK-2-BREAKS-THE-SERVER — the SDK's disposition, in FOUR representations (doc 85 §7g)
# ======================================================================================
# `mcp_available()` used to return a bare bool built from `except ImportError: return False`, so
# three different facts collapsed into one `False`: the SDK is not installed, the SDK is installed
# but at a major mokata cannot use, and the SDK is installed at a usable major but its own
# dependency is missing. No caller could tell them apart, so every caller picked the safe-looking
# meaning — "not installed" — and every message, skip and remedy downstream was written for it.
#
# That is not hypothetical. `mcp` 2.0.0 (2026-07-28) removed `mcp.server.fastmcp` outright; with no
# upper bound in `pyproject.toml` a fresh resolve took it, `mcp_available()` said False, and both
# the error message ("not installed") and its remedy ("`pip install -U mokata`", which re-resolves
# to the same 2.0.0) were wrong. v0.0.17 shipped eleven days into that break and CI stayed green,
# because nine `skipUnless(mcp_available())` decorators read the same False as "nothing to grade".
#
# The fix is §7g's: SPLIT THE REPRESENTATION, and make each answer carry its own provenance —
# WHICH version was found and WHAT the import actually said.

#: The `>=1.30` half of pyproject's `mcp>=1.30,<2`.
SDK_MIN_VERSION = (1, 30)
#: The `<2` half. 2.0.0 removed `mcp.server.fastmcp` entirely, so supporting 2.x is a PORT, not a
#: version bump. `test_mcp_sdk_2_breaks_the_server` asserts both constants against pyproject, so
#: the guard is pinned to the bound pip actually enforces rather than to a string typed twice.
SDK_MAJOR_CEILING = 2

SDK_SUPPORTED = "supported"          # importable, and within the declared bound
SDK_ABSENT = "absent"                # no `mcp` distribution at all (a stripped env)
SDK_INCOMPATIBLE = "incompatible"    # installed at a major/version mokata cannot use — THE DEFECT
SDK_BROKEN = "broken"                # a supported version, but its own import fails

#: How mokata names the requirement to a human. Derived from the two constants above so the
#: message cannot drift from the check that produced it.
SDK_REQUIREMENT = f"mcp>={'.'.join(str(p) for p in SDK_MIN_VERSION)},<{SDK_MAJOR_CEILING}"


class SdkDisposition:
    """What the MCP SDK is doing in THIS interpreter, plus the evidence for that answer.

    `state` is one of the four `SDK_*` constants; `version` is the version found (None when there
    is no distribution metadata); `detail` is the underlying import error text, kept rather than
    swallowed so a `BROKEN` answer can name the dependency that is actually missing.
    """

    __slots__ = ("state", "version", "detail")

    def __init__(self, state: str, version: Optional[str] = None, detail: str = "") -> None:
        self.state = state
        self.version = version
        self.detail = detail

    def __repr__(self) -> str:                                   # pragma: no cover - debug aid
        return f"SdkDisposition({self.state!r}, version={self.version!r})"

    def __eq__(self, other: Any) -> bool:
        return (isinstance(other, SdkDisposition) and self.state == other.state
                and self.version == other.version and self.detail == other.detail)

    @property
    def usable(self) -> bool:
        return self.state == SDK_SUPPORTED

    def diagnosis(self) -> str:
        """The cause and a remedy THAT WORKS — one message per state, never shared.

        doc 85 §7g's corollary: a refusal pointing at a remedy nobody can act on is the defect in
        a new costume. The shipped message told a user whose SDK was installed that it was not,
        and told them to reinstall mokata — which re-resolves to the same incompatible SDK and
        reproduces the break. Each branch below is checked by
        `test_mcp_sdk_2_breaks_the_server.TestTheRemedyMustActuallyWork`.
        """
        if self.state == SDK_SUPPORTED:
            return f"the MCP SDK ({self.version or 'unknown version'}) is usable."
        if self.state == SDK_INCOMPATIBLE:
            message = (
                f"the installed MCP SDK is `mcp {self.version}`, which mokata cannot use "
                f"(mokata needs `{SDK_REQUIREMENT}`).\n"
                f"  Cause: this SDK does not provide `mcp.server.fastmcp`, the module the mokata "
                f"MCP server is built on — `mcp` 2.0.0 removed it. Supporting 2.x is a port, not "
                f"a version bump.\n"
                f"  Fix:   pin the SDK below 2 — `pip install 'mcp<2'` — then start "
                f"`mokata-mcp` again.\n"
                f"  ⚠ `pip install -U mokata` does NOT help: it re-resolves the same "
                f"incompatible SDK and reproduces this exact failure.")
            return f"{message}\n  Detail: {self.detail}" if self.detail else message
        if self.state == SDK_BROKEN:
            return (
                f"the MCP SDK is installed (`mcp {self.version or 'unknown version'}`) but cannot "
                f"be imported — one of ITS OWN dependencies is missing.\n"
                f"  Fix:   repair the SDK's dependencies — "
                f"`pip install --force-reinstall '{SDK_REQUIREMENT}'`.\n"
                f"  Detail: {self.detail}")
        return (
            "the MCP SDK (`mcp`) is not installed, so the mokata MCP server cannot start.\n"
            "  Cause: your mokata install is missing the `mcp` package (a required dependency).\n"
            "  Fix:   reinstall mokata — `pip install -U mokata` — to restore the SDK. The "
            "mokata CLI works fully without the MCP server.")


def _parse_version(version: Optional[str]) -> Optional[tuple]:
    """The leading numeric release of a PEP 440 version, as a tuple. None when unparseable.

    Deliberately tiny: mokata needs only "which major/minor is this", and pulling `packaging` in
    for it would make a version check a new runtime dependency of the check that exists to keep
    runtime dependencies honest.
    """
    if not version:
        return None
    head = re.match(r"\d+(?:\.\d+)*", version.strip())
    if head is None:
        return None
    return tuple(int(part) for part in head.group(0).split("."))


def _within_declared_bound(release: tuple) -> bool:
    """`SDK_MIN_VERSION <= release` and the major is below `SDK_MAJOR_CEILING` — i.e. exactly
    what `SDK_REQUIREMENT` tells pip, evaluated in-process."""
    return release >= SDK_MIN_VERSION and release[0] < SDK_MAJOR_CEILING


def classify_sdk(version: Optional[str], import_error: Optional[BaseException]) -> SdkDisposition:
    """Turn (version found, import outcome) into one of the four dispositions.

    Pure, so the four states can be graded without four machines — `classify_sdk` is the whole
    decision and `sdk_state()` below is only the two measurements that feed it.
    """
    release = _parse_version(version)
    if release is not None and not _within_declared_bound(release):
        # Checked BEFORE the import outcome on purpose: under `mcp` 2.0.0 the import fails with
        # ModuleNotFoundError, which is precisely the evidence the old code read as "absent".
        return SdkDisposition(SDK_INCOMPATIBLE, version,
                              str(import_error) if import_error else "")
    if import_error is None:
        return SdkDisposition(SDK_SUPPORTED, version)

    # WHICH module was missing decides the rest, and the version cannot answer it.
    #
    # An SDK that does not carry `mcp.server.fastmcp` is unusable no matter what version it
    # claims — that is what *incompatible* means — whereas a missing `jsonschema` is a broken
    # machine mokata can tell the user to repair. Discriminating on the missing module's NAME
    # rather than on a version range is what makes this catch a break NOBODY PREDICTED: it does
    # not depend on the ceiling having been set correctly in advance.
    #
    # ⚠ This branch exists because the fix was probed against the world of 2026-07-28 — bound
    # widened, `mcp` 2.0.0 installed — and `classify_sdk` answered BROKEN, which is skippable.
    # The guard reported `OK (skipped=2)`: the very false green this function exists to end,
    # rebuilt inside the fix for it. `No module named 'mcp'` (the genuinely absent case) names
    # the namespace WITHOUT a dot, so the `mcp.` prefix separates the two cleanly.
    missing = getattr(import_error, "name", None) or ""
    if missing.startswith("mcp."):
        return SdkDisposition(SDK_INCOMPATIBLE, version, str(import_error))
    if version is None:
        # No distribution metadata AND the import failed — there is nothing installed.
        return SdkDisposition(SDK_ABSENT, None, str(import_error))
    # A version inside the bound that will not import for a reason outside the `mcp` namespace:
    # the SDK's own dependency is missing (`mcp` hard-requires `jsonschema>=4.20.0`, which CI's
    # `jsonschema: absent` leg removes).
    return SdkDisposition(SDK_BROKEN, version, str(import_error))


def sdk_state() -> SdkDisposition:
    """Measure the installed MCP SDK: its declared version, and whether it actually imports.

    The version comes from distribution METADATA, which is readable even when the package cannot
    be imported — that is what makes `incompatible` distinguishable from `absent` at all. The SDK
    itself stays LAZILY imported (the import is inside this function, keyed by string — there is
    still no top-level `import mcp`), so the core and CLI keep importing in a stripped env.
    """
    import importlib
    import importlib.metadata as metadata

    try:
        version: Optional[str] = metadata.version("mcp")
    except metadata.PackageNotFoundError:
        # NARROW on purpose (D5): "there is no `mcp` distribution metadata" is the only condition
        # this fallback is honest about, and a vendored SDK on sys.path is exactly that — no
        # metadata, but it imports fine, so the import outcome below decides. Any OTHER metadata
        # failure must propagate rather than be silently read as "no version known": that path
        # would classify an INCOMPATIBLE SDK as ABSENT and hand the user the wrong remedy, which
        # is the defect this function exists to end.
        version = None

    import_error: Optional[BaseException] = None
    try:
        importlib.import_module("mcp.server.fastmcp")
    except ImportError as exc:
        import_error = exc
    return classify_sdk(version, import_error)


def mcp_available(state: Optional[SdkDisposition] = None) -> bool:
    """True only when the SDK is importable AND within the declared bound.

    Kept as the one-line predicate for callers that genuinely only need "can the server start"
    (`main`, and the historical `mokata.mcp_server.mcp_available` patch point). Anything that
    reports a FAILURE to a human must use `sdk_state()` instead — a bool cannot say which of the
    three failures it is, and picking the wrong one is what shipped a remedy that loops.
    """
    return (sdk_state() if state is None else state).usable


def _public_module() -> Any:
    """The compat surface callers monkeypatch — the `mokata.mcp_server` shim, falling back to
    this module. `main` resolves `mcp_available` through it so the historical patch point
    (`mokata.mcp_server.mcp_available = ...`) keeps working unchanged after the package split
    (zero behavior change)."""
    return sys.modules.get("mokata.mcp_server", sys.modules[__name__])


_FRONT_DOOR_CLASS: Any = None


def _mokata_fastmcp() -> Any:
    """`_MokataFastMCP` — FastMCP with mokata's FRONT DOOR on `call_tool` (0.0.28 I1,
    `MCP-FIRST-CALL-FAILS`). Built lazily: the SDK stays a lazy import.

    `call_tool` runs `validation.validate_call` against the tool's LIVE input schema (what the
    client was shown) BEFORE FastMCP's own pre-parse, so an unknown argument name is refused with
    the name it probably meant instead of being silently dropped, a missing required argument is
    refused instead of defaulting into an empty write, and an ambiguous boolean is refused instead
    of being guessed. Any `ToolError` FastMCP still raises from a pydantic validation error (a
    nested item of the wrong shape) becomes the SAME `refused` result — never the raw SDK text."""
    global _FRONT_DOOR_CLASS
    if _FRONT_DOOR_CLASS is not None:
        return _FRONT_DOOR_CLASS
    from mcp.server.fastmcp import FastMCP
    from mcp.server.fastmcp.exceptions import ToolError

    class _MokataFastMCP(FastMCP):
        def _setup_handlers(self) -> None:
            # R4 (0.0.31): the protocol `tools/list` is the TIERED listing (core ∪ loaded groups);
            # `list_tools()` and the tool manager keep the whole registry, every tool callable.
            super()._setup_handlers()
            self._mcp_server.list_tools()(self._listed_tools)
            low, made = self._mcp_server, self._mcp_server.create_initialization_options

            def _opts(notification_options=None, experimental_capabilities=None, **kw):
                from mcp.server.lowlevel.server import NotificationOptions
                return made(notification_options or NotificationOptions(tools_changed=True),
                            experimental_capabilities or {}, **kw)
            low.create_initialization_options = _opts

        async def _listed_tools(self) -> Any:
            shown = set(tiers.listed_tools())
            return [t for t in await self.list_tools() if t.name in shown]

        async def call_tool(self, name: str, arguments: Dict[str, Any]) -> Any:
            if name == "tools_load":
                import anyio
                out = await self._call_checked(name, arguments)
                try:
                    await self.get_context().session.send_tool_list_changed()
                except (AttributeError, LookupError, ValueError, RuntimeError,
                        anyio.ClosedResourceError, anyio.BrokenResourceError):
                    pass                                  # no live session (an in-process call)
                return out
            return await self._call_checked(name, arguments)

        async def _call_checked(self, name: str, arguments: Dict[str, Any]) -> Any:
            tool = self._tool_manager.get_tool(name)
            if tool is None:
                return await super().call_tool(name, arguments)
            try:
                served = validate_call(name, tool.parameters, arguments)
            except ValidationError as bad:
                return tool.fn_metadata.convert_result(with_remedy(refusal(bad, name)))
            try:
                return await super().call_tool(name, served)
            except ToolError as exc:
                bad = _pydantic_fault(exc, tool.parameters)
                if bad is None:
                    raise
                return tool.fn_metadata.convert_result(with_remedy(refusal(bad, name)))

    _FRONT_DOOR_CLASS = _MokataFastMCP
    return _MokataFastMCP


def _pydantic_fault(exc: BaseException, schema: Dict[str, Any]) -> Optional[ValidationError]:
    """The caller-side field a pydantic validation error names, as mokata's `ValidationError`, or
    None when the `ToolError` was not an argument fault. Never carries pydantic's text (it quotes the
    input value)."""
    from .validation import _type_hint
    cause = exc.__cause__
    try:
        import pydantic
    except ImportError:                                   # pragma: no cover - the SDK requires it
        return None
    if not isinstance(cause, pydantic.ValidationError):
        return None
    errors = cause.errors(include_input=False, include_url=False)
    loc = errors[0].get("loc") if errors else ()
    field = str(loc[0]) if loc else "arguments"
    props = (schema or {}).get("properties") or {}
    hint = _type_hint(props[field]) if field in props else "<see the tool's inputSchema>"
    where = ".".join(str(p) for p in loc[1:])
    return ValidationError(field, ("has the wrong shape" + (f" at `{where}`" if where else "")
                                   + f"; expected {hint}"),
                           accepted=sorted(props), retry_with={field: hint})


def build_server() -> Any:
    """Construct the FastMCP server with every tool registered.

    The `mcp` SDK is an unconditional dependency, but that is NOT a guarantee this succeeds:
    `mcp>=1.2` carried no upper bound until 0.0.18, so between 2026-07-28 (when `mcp` 2.0.0
    removed `mcp.server.fastmcp`) and this fix, a healthy `pip install mokata` was exactly what
    produced an SDK the server cannot build on. The docstring here previously said this "succeeds
    on any healthy `pip install mokata`" — prose that justified the behaviour rather than
    describing it, and that had been false for fifteen days (doc 85 §7h).

    So the failure is DIAGNOSED rather than assumed: `sdk_state()` says which of absent /
    incompatible / broken it is, and the RuntimeError carries that state's own remedy.
    """
    # Resolved through `_public_module()`, the SAME seam `main` uses. When these two read the SDK
    # through different names, an import-order accident decides which one a caller (or a test)
    # actually patched — `main` would clear its own gate and then `build_server` would raise from
    # the other module. One seam, one answer.
    state = _public_module().sdk_state()
    if not state.usable:
        raise RuntimeError(f"the mokata MCP server cannot be built: {state.diagnosis()}")
    _install_delivery_hook()                              # round 5: consume on delivery (M2)
    try:
        from mcp.server.fastmcp import FastMCP
        from mcp.types import ToolAnnotations
    except ImportError as exc:  # pragma: no cover - the state flipped between check and import
        raise RuntimeError(
            f"the mokata MCP server cannot be built: {sdk_state().diagnosis()}") from exc

    from .tool_annotations import annotations_for, description_for

    # 0.0.28 I1 (H3, `MCP-STDERR-WEDGE`) — WARNING, not the SDK's INFO: steady-state serving
    # writes NOTHING to stderr per request. A client that does not drain stderr froze the server at
    # call ~1500 (a full pipe blocks the logging write on the event loop).
    server = _mokata_fastmcp()(SERVER_NAME, log_level="WARNING")
    for spec in TOOLS:
        # MCP-R.D0: every served tool call rides `_serve` — self-registers this window (R5), runs
        # under the MCP-surface budget (R1), and returns a single-vocab structured status (R2/R3/R6).
        # MCP-R.D1a: project the tool's `kind` (+ the grounded open-world set) into MCP annotations
        # so the client can reason read-vs-write / reaches-out BEFORE calling — metadata only, it
        # leaves the inputSchema (D0's parity guarantee) and every tool result byte-identical.
        # MCP-R.D2: a gated write's description carries the shared OUTCOMES contract (proposal /
        # human-declined / server-error + the `mokata approve --list` fallback), appended once from
        # `kind` rather than re-prosed per tool. Read tools stay byte-identical. Metadata only —
        # like D1a's annotations it changes no input schema and no tool result.
        server.add_tool(_offloop(_serve(spec.fn, name=spec.name, kind=spec.kind)), name=spec.name,
                        description=description_for(spec.kind, spec.name, spec.fn.__doc__ or ""),
                        annotations=ToolAnnotations(**annotations_for(spec.kind, spec.name)))
    # 0.0.28 I2 (`tools/list` budget) — pydantic stamps a `title` on every schema node that only
    # restates the parameter's own name ("path" -> "Path"); a model learns nothing from it and it
    # was ~1 in 6 bytes of `tools/list`. Validation never reads it (the front door reads types,
    # enums and `required`; FastMCP validates against its own arg model).
    for tool in server._tool_manager.list_tools():
        _drop_titles(tool.parameters)
    return server


def _drop_titles(node: Any) -> None:
    """Remove pydantic's generated `title` from every schema node, in place. A `properties` map is
    names -> schemas, so a parameter NAMED `title` (spec_emit's) is kept; only schema keys go."""
    if isinstance(node, list):
        for item in node:
            _drop_titles(item)
        return
    if not isinstance(node, dict):
        return
    if isinstance(node.get("title"), str):
        del node["title"]
    for key, value in node.items():
        if key in ("properties", "$defs") and isinstance(value, dict):
            for sub in value.values():
                _drop_titles(sub)
        else:
            _drop_titles(value)
