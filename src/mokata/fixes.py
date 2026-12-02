"""0.0.30 lane D (FR-4) — the ONE fix-and-cost door.

Every degraded or "not ready" message mokata prints names ONE command that is valid on the user's
route, and what running it costs (download, time, disk, restart). Before this module each surface
spelled its own: a doctor finding, an IDE Health row, the search card, the per-turn hint and the
setup table printed different commands for the same missing thing, and none said what the command
would cost. A user who meets "not built" decides whether to act on the cost, so a fix without one is
half a fix.

THE CONTRACT
  * `Fix(command, cost, restart)` — a `str` whose text is `render(...)` of itself, so every place a
    fix travels as text (a JSON row, an f-string, a hook line) carries the same words, and the parts
    stay readable as attributes (`.command`, `.cost`, `.restart`).
  * `fix_for(capability, state, route=None)` — the table. `route` is "cli" or "plugin"; None asks
    `plugin_runtime.on_plugin_route()`. A plugin-route command is a slash command (`slash_command`);
    there is no `mokata` binary on that route — a CLI-only command runs in the plugin's pinned env
    through `uvx --offline` (`_cli`).
  * `render(fix)` — "`<command>` — costs: <cost>[; then restart Claude Code]".
  * `parse(text)` — the inverse check every surface test uses: exactly one backticked command and
    one `costs:` clause, or None.
  * `COSTS` — the measured numbers (`tests/data/first_run_measured.json` holds what was measured;
    a test keeps the two equal). Two install numbers are kept APART: `full-install` is the CLI
    route's installed uv-tool env, `plugin-env` the uv cache growth on the plugin route (L4).

Stdlib only at import: the hooks import it. The route lookup and the install-line lookup import
mokata modules lazily, inside the call."""
from __future__ import annotations

import re
from typing import Dict, Mapping, Optional, Tuple

ROUTE_CLI = "cli"
ROUTE_PLUGIN = "plugin"
ROUTES = (ROUTE_CLI, ROUTE_PLUGIN)

#: The measured costs. Each value is what a message says; `first_run_measured.json` carries the
#: number it was rendered from, and `FixDoor.CostsMeasured` keeps the two in step.
COSTS: Dict[str, str] = {
    # CLI route: the installed size of `uv tool install "mokata[full]"`.
    "full-install": "a one-time ~360 MB download into mokata's environment",
    # Plugin route: what the MCP server's first start adds to uv's cache.
    "plugin-env": "a one-time ~400 MB download (about 100 packages) into uv's cache",
    # The semantic model (model2vec potion-base-8M).
    "model": "a one-time ~30 MB download from huggingface.co",
    # code-review-graph's index: measured per-file rates (ide/firstrun.py). WHERE it runs depends
    # on the command (r2 M3): `fix_for` prefixes `FOREGROUND` or `BACKGROUND`, never this value.
    "graph-build": "about 0.03 s and 150 KB on disk per source file",
    # The meaning-search index (the IDE's consented Build).
    "meaning-build": "runs on this machine, about 0.007 s and 12 KB on disk per source file",
    # A command that only reads, or rewrites a few small files.
    "none": "nothing to download, seconds",
}

#: The size literals the costs above are rendered from — the one place a size is typed.
MODEL_SIZE = "~30 MB"
PLUGIN_ENV_SIZE = "~400 MB"
FULL_INSTALL_SIZE = "~360 MB"
#: The plugin route's first-run download, in the words the SessionStart briefing uses.
FIRST_RUN_COST = "about 100 packages (~400 MB in uv's cache; seconds on a fast link, minutes on a slow one)"

_RESTART = "then restart Claude Code"

#: Where a build command runs, said beside its rate (r2 M3). `mokata graph build` holds the terminal
#: with progress (`cmd_graph_build`); setup STARTS the build detached and does not wait for it.
FOREGROUND = "runs in the foreground with progress, "
BACKGROUND = "runs in the background, "


class Fix(str):
    """One command plus its cost (and whether a restart follows). The string IS the rendered line."""

    command: str
    cost: str
    restart: bool

    def __new__(cls, command: str, cost: str, restart: bool = False) -> "Fix":
        if not command or "`" in command:
            raise ValueError(f"a fix names exactly one command, without backticks: {command!r}")
        if not cost:
            raise ValueError("a fix always states its cost")
        text = f"`{command}` — costs: {cost}" + (f"; {_RESTART}" if restart else "")
        obj = super().__new__(cls, text)
        obj.command, obj.cost, obj.restart = command, cost, bool(restart)
        return obj

    def __reduce__(self):            # pickling/copy keep the parts
        return (Fix, (self.command, self.cost, self.restart))


def render(fix: Fix) -> str:
    """The one line a surface prints for `fix`."""
    return str.__str__(fix)


_PARSE = re.compile(r"`([^`]+)`")


def parse(text: str) -> Optional[Tuple[str, str]]:
    """`(command, cost)` when `text` carries exactly one backticked command and one `costs:`
    clause after it; else None. The check every degraded-surface test applies."""
    if not isinstance(text, str):
        return None
    cmds = _PARSE.findall(text)
    if len(cmds) != 1 or text.count("costs:") != 1:
        return None
    after = text.split("`" + cmds[0] + "`", 1)[1]
    if "costs:" not in after:
        return None
    cost = after.split("costs:", 1)[1].strip().rstrip(".")
    return (cmds[0], cost) if cost else None


def route_of(env: Optional[Mapping[str, str]] = None) -> str:
    from .plugin_runtime import on_plugin_route
    return ROUTE_PLUGIN if on_plugin_route(env) else ROUTE_CLI


def _slash(name: str, root: Optional[str], route: str) -> str:
    """The slash command as `slash_command` derives it for `route` (the plugin route is always
    namespaced; the CLI route honours a bare command file carrying mokata's mark)."""
    from .plugin_runtime import slash_command
    return slash_command(name, root, env={"MOKATA_VIA_PLUGIN": "1"} if route == ROUTE_PLUGIN
                         else {})


def _install_line(extra: str, only: Optional[Tuple[str, ...]] = None) -> str:
    from .install_route import plan_extra_install
    return plan_extra_install(extra, only=only).display


def setup_line(mode: str, route: Optional[str] = None) -> str:
    """The ONE setup command for `mode` on `route`: the slash command on the plugin route (it runs
    the plugin's pinned env), the CLI command otherwise."""
    route = route or route_of()
    if route == ROUTE_PLUGIN:
        return f"{_slash('setup', None, ROUTE_PLUGIN)} {mode}"
    return f"mokata setup claude --mode {mode}"


_setup = setup_line


def _cli(args: str, route: str) -> str:
    """A CLI-only command on `route`. The plugin route has no `mokata` binary and no slash command
    for these, so it runs the SAME command in the plugin's pinned, already-cached environment —
    `--offline`, so naming it never starts a download."""
    if route != ROUTE_PLUGIN:
        return f"mokata {args}"
    from . import __version__
    from .plugin_runtime import PIN_EXTRA, UV_PYTHON
    return (f'uvx --offline --python "{UV_PYTHON}" --from "mokata[{PIN_EXTRA}]=={__version__}" '
            f"mokata {args}")


def _doctor(route: str, root: Optional[str]) -> str:
    return _slash("doctor", root, route) if route == ROUTE_PLUGIN else "mokata doctor"


_EXTRA_OF = {"lexical": "ide", "meaning": "embeddings", "code-graph": "full", "ts": "graph-ts"}
_NEEDS_OF = {"code-graph": ("code-review-graph",)}

#: Every (capability, state) the door answers. `FixDoor.Table` renders each on both routes.
TABLE: Tuple[Tuple[str, str], ...] = (
    ("code-graph", "unbuilt"), ("code-graph", "failed"), ("code-graph", "not-wired"),
    ("code-graph", "not-installed"), ("code-graph", "unreachable"), ("code-graph", "timeout"),
    ("ts", "not-installed"), ("lexical", "not-installed"),
    ("meaning", "not-installed"), ("meaning", "model-not-local"), ("meaning", "unbuilt"),
    ("meaning", "failed"), ("meaning", "model-unfetchable"),
    ("embedder", "not-wired"), ("embedder", "uncommitted"), ("code-graph", "unpinned"), ("setup", "not-set-up"), ("setup", "unwired"),
    ("plugin-env", "downloading"), ("mcp", "reconnect"), ("hooks", "down"),
    ("memory", "unreadable"), ("doctor", "check"), ("console-script", "unresolved"), ("mokata", "restart-ide"),
    ("mokata", "skills-stale"), ("uv", "missing"), ("plugin", "inconsistent"),
    ("mokata", "outdated"), ("code-graph", "not-adopted"), ("symbol", "unresolved"),
    ("graph-required", "on"),
)


def fix_for(capability: str, state: str, route: Optional[str] = None, *,
            root: Optional[str] = None, mode: Optional[str] = None) -> Fix:
    """The ONE fix for `capability` in `state` on `route`. Raises KeyError for a pair the table
    does not hold — a new degraded state needs a row here, never a string at its call site.
    `mode` is the adoption mode a setup re-run should name when the caller knows it (setup's own
    table re-runs the mode the user picked); a caller that does not know gets the row's default."""
    route = route or route_of()
    if route not in ROUTES:
        raise ValueError(f"unknown route {route!r}; one of {ROUTES}")
    key = (capability, state)
    plugin = route == ROUTE_PLUGIN
    if key in (("code-graph", "unbuilt"), ("code-graph", "failed")):
        if plugin:
            return Fix(_setup("full", route), BACKGROUND + COSTS["graph-build"])
        return Fix("mokata graph build", FOREGROUND + COSTS["graph-build"])
    if key == ("code-graph", "not-wired"):
        return Fix(_setup("full", route), BACKGROUND + COSTS["graph-build"])
    if key == ("code-graph", "not-adopted"):
        # the graph.required refusal's ADOPT road: pin the graph (CLI), or the full mode (plugin)
        if plugin:
            return Fix(_setup("full", route), BACKGROUND + COSTS["graph-build"])
        return Fix("mokata graph adopt", COSTS["none"])
    if key == ("symbol", "unresolved"):
        # the refusal's CHECK THE TARGET road: how the code spells the name
        return Fix(_cli("query defs <symbol>", route), COSTS["none"])
    if key == ("graph-required", "on"):
        # the one-time notice's off switch
        return Fix(_cli("config set settings.graph.required false", route), COSTS["none"])
    if key == ("code-graph", "unreachable"):
        return Fix(_doctor(route, root), COSTS["none"])
    if key == ("code-graph", "timeout"):
        # A1: the tool is running but not answering — re-adopting it is the wrong remedy
        return Fix(_doctor(route, root), COSTS["none"] + "; it shows whether code-review-graph "
                   "is answering and where its index and log are")
    if state == "not-installed" and capability in _EXTRA_OF:
        if plugin:
            # the plugin's pinned env is `mokata[full]`: a missing package there is a broken env
            return Fix("/plugin update mokata@mostack", COSTS["plugin-env"])
        return Fix(_install_line(_EXTRA_OF[capability], _NEEDS_OF.get(capability)),
                   COSTS["full-install"])
    if key in (("meaning", "model-not-local"), ("meaning", "model-unfetchable")):
        return Fix(_setup(mode or "memory", route), COSTS["model"])
    if key in (("meaning", "unbuilt"), ("meaning", "failed")):
        # J14: setup no longer builds it — the IDE's Build row does, after showing its cost
        return Fix(_slash("watch", root, route) if plugin else "mokata ide", COSTS["meaning-build"])
    if key == ("embedder", "uncommitted"):
        return Fix(_setup("memory", route) if plugin else
                   "mokata config set settings.memory.embedder auto", COSTS["none"])
    if key == ("code-graph", "unpinned"):
        return Fix(_setup("full", route) if plugin else "mokata graph adopt", COSTS["none"])
    if key == ("embedder", "not-wired"):
        return Fix(_setup(mode or "memory", route), COSTS["none"])
    if key in (("setup", "not-set-up"), ("setup", "unwired")):
        return Fix(_setup("full", route), COSTS["none"], restart=not plugin)
    if key == ("plugin-env", "downloading"):
        return Fix(_setup("full", ROUTE_PLUGIN),
                   f"{COSTS['plugin-env']}, already under way: run it again when /mcp shows "
                   f"mokata connected, or select Reconnect there if it shows failed")
    if key == ("mcp", "reconnect"):
        return Fix("/mcp", "nothing to download: select mokata, then Reconnect")
    if key in (("hooks", "down"), ("memory", "unreadable"), ("doctor", "check")):
        return Fix(_doctor(route, root), COSTS["none"])
    if key == ("console-script", "unresolved"):
        if plugin:
            return Fix(_setup("full", ROUTE_PLUGIN), COSTS["none"])
        return Fix(_install_line("full"), COSTS["full-install"], restart=True)
    if key == ("uv", "missing"):
        import sys
        from .plugin_runtime import UV_INSTALL_LINES
        lines = dict(UV_INSTALL_LINES)
        osname = ("Windows" if sys.platform.startswith("win") else
                  "macOS" if sys.platform == "darwin" else "Linux")
        line = next((v for k, v in lines.items() if osname.lower() in k.lower()),
                    next(iter(lines.values())))
        return Fix(line.split("   (or:")[0], "a small one-time download of uv itself", restart=True)
    if key == ("plugin", "inconsistent"):
        return Fix("/plugin update mokata@mostack", COSTS["plugin-env"], restart=True)
    if key == ("mokata", "outdated"):
        if plugin:
            return Fix("/plugin update mokata@mostack", COSTS["plugin-env"], restart=True)
        return Fix("mokata update", COSTS["full-install"])
    if key == ("mokata", "restart-ide"):
        return Fix(_slash("watch", root, route) if plugin else "mokata ide", COSTS["none"])
    if key == ("mokata", "skills-stale"):
        return Fix(_setup("full", route) if plugin else "mokata setup claude --skills-only",
                   COSTS["none"])
    raise KeyError(f"no fix row for {key!r}")


__all__ = ["BACKGROUND", "COSTS", "FIRST_RUN_COST", "FOREGROUND", "FULL_INSTALL_SIZE", "Fix",
           "MODEL_SIZE", "PLUGIN_ENV_SIZE",
           "ROUTES", "ROUTE_CLI", "ROUTE_PLUGIN", "TABLE", "fix_for", "parse", "render", "route_of",
           "setup_line"]
