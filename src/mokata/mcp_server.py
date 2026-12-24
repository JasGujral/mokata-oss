"""`mokata.mcp_server` — the `mokata-mcp` console entry point (`mokata.mcp_server:main`, see pyproject
[project.scripts]) and `python -m mokata.mcp_server`.

It is NOT a re-export of the `mokata.mcp` package: the tool functions, the registry and the SDK
disposition live in `mokata.mcp.tools_*`, `mokata.mcp.registry` and `mokata.mcp.sdk`, and callers import
them there. What stays here is what the entry point itself needs:

  * `main`, the console entry point;
  * `sdk_state`, `mcp_available` and `build_server`, the three names `main` resolves THROUGH this module
    (`mcp.sdk._public_module`), so a caller can still substitute one of them on the module that is running;
  * the tool modules, imported only for their side effect — importing a tool module registers its tools
    into `TOOLS`, and the server must start with the full set.

The MCP SDK is still imported LAZILY (inside `mokata.mcp.sdk.build_server`), so importing this module never
imports the SDK — the core and CLI keep importing it even in a stripped/broken env where the SDK is absent.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

from .mcp import tools_read, tools_review, tools_runs, tools_sessions, tools_write  # noqa: F401 - register every tool into TOOLS
from .mcp.sdk import build_server, mcp_available, sdk_state  # noqa: F401 - the names `main` resolves through this module
from .mcp.server import main

__all__ = ["build_server", "main", "mcp_available", "sdk_state"]


if __name__ == "__main__":
    raise SystemExit(main())
