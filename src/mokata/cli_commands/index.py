"""index / lat-check / coverage — the freshness index, @lat drift scan, and capability coverage report."""
from __future__ import annotations

from ._common import add_command

import argparse

from ..knowledge.index import coverage_line, skipped_checkout_lines
from ._common import (
    AdapterContract,
    negotiate,
    overlapping_capabilities,
    KnowledgeIndex,
    KnowledgeLayer,
    lat_check,
    _load_surface,
)


def cmd_index(args: argparse.Namespace) -> int:
    # B4 — build/refresh the per-file freshness index; report what changed + stale files.
    surface = _load_surface(args.path)
    store = surface.state
    data = store.read("knowledge_index")
    idx = KnowledgeIndex.from_dict(data) if data else KnowledgeIndex()
    if data is None:
        built = idx.build(surface.root)
        print(f"index: built {len(built)} file(s)")
    else:
        d = idx.diff(surface.root)
        reindexed = idx.reindex(surface.root)
        print(f"index: reindexed {len(reindexed)} changed, "
              f"+{len(d['added'])} added, -{len(d['removed'])} removed")
    store.write("knowledge_index", idx.to_dict())
    print(f"index: tracking {len(idx.entries)} file(s)")
    # 0.0.17 stage 21 — a nested checkout (a vendored dependency, a submodule, a worktree) is a
    # DIFFERENT repo's source: indexing it double-counts every symbol it holds, and this index
    # feeds impact analysis and blast radius. It is skipped — and SAID, here, beside the counts
    # it changes and the degrade line below, because a user who vendored that dependency on
    # purpose would otherwise just find it unsearchable with nothing to read.
    for line in skipped_checkout_lines(idx.skipped_checkouts):
        print(line)
    # Coverage is part of "done": the index covers Python only, and a TS/JS/Go repo must read that.
    print(coverage_line(idx.coverage()))
    # Stage 35f: name the code-graph backend the refresh runs against — the adopted graph
    # (e.g. code-review-graph) when present, the floor when not. Degrade-clean: never a hard error.
    # (The example read `neo4j` until 0.0.18 stage 14 removed it; an example is a claim.)
    layer = KnowledgeLayer.from_surface(surface)
    if layer.uses_graph:
        print(f"index: code graph '{layer.backend_name}' wired — "
              f"`mokata lat-check` flags drift against it.")
    else:
        print("index: no code graph wired — refresh runs on the grep floor "
              "(`mokata lat-check` still flags concept drift lexically).")
    return 0


def cmd_coverage(args: argparse.Namespace) -> int:
    # A6 — treat the manifest's tools as adapters; report capability coverage + gaps.
    surface = _load_surface(args.path)
    m = surface.manifest
    adapters = [AdapterContract(name=tid, provides=[t.get("provides")],
                                kind=t.get("kind", "external"))
                for tid, t in m.tools.items() if t.get("provides")]
    report = negotiate(list(m.capabilities), adapters)
    print(report.render())
    overlaps = overlapping_capabilities(m)
    if overlaps:
        print("overlaps (resolved by manifest precedence):")
        for need, providers in overlaps.items():
            print(f"  {need}: {' > '.join(providers)}")
    return 0


def cmd_lat_check(args: argparse.Namespace) -> int:
    # B5 — scan @lat anchors and flag concept drift (degrades cleanly when absent).
    surface = _load_surface(args.path)
    report = lat_check(surface.root)
    print(report.render())
    return 1 if report.has_drift else 0


def register(sub, common):
    p_index = add_command(sub, "index", group="knowledge", engage='Engage when you want to build or refresh the freshness index and find which files are stale since they were last indexed', not_='for a database index or a search engine index in your app', parents=[common],
        help="build/refresh the freshness index (incremental); report stale files",
    )
    p_index.set_defaults(func=cmd_index)

    p_lat = add_command(sub, "lat-check", group="knowledge", engage='Engage when you want to scan the @lat anchors in the code and find concept drift between the anchored text and the code', not_='for latency measurement (that is optimize)', parents=[common],
        help="scan @lat anchors and flag concept drift (degrades cleanly when absent)",
    )
    p_lat.set_defaults(func=cmd_lat_check)

    p_cov = add_command(sub, "coverage", group="governance", engage='Engage when you ask which capabilities are covered, which tools are missing for a layer, or where two tools overlap', not_='for test coverage or line coverage of your code', parents=[common],
        help='report which capabilities are covered by an installed tool, the unmet gaps and the overlaps',
    )
    p_cov.set_defaults(func=cmd_coverage)


__all__ = [
    "cmd_index",
    "cmd_coverage",
    "cmd_lat_check",
]
