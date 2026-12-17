"""0.0.30 lane C — the write-site enumerator the writer ledger grades (`test_c_writer_ledger`).

The predicate is `0030-evidence/C/scan_rmw.py` §4's, unchanged: a call that can put bytes at a path —
`atomic_write_*`, `Path.write_*`, `os.replace`/`os.rename`, `json.dump`, `open(…, w/a/x)`, a two-argument
`.write(k, v)`, a `.update(k, fn)`. Each site is reported as (module path under `src/mokata`, the
qualified name of its enclosing function or class, the call name). Pure AST, no import of the code.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import ast
import os

import _support

WRITE_CALLS = {"atomic_write_text", "atomic_write_bytes", "write_text", "write_bytes", "replace",
               "rename", "dump",
               # 0.0.30 C — the door itself and its aside primitives: a caller of these writes too
               "rmw_json", "set_aside", "copy_aside"}

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "mokata")


def _is_write(n: ast.Call) -> "str | None":
    f = n.func
    name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
    hit = name in WRITE_CALLS
    if name in ("replace", "rename"):        # os.replace / os.rename only, never str.replace
        hit = isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "os"
    if name == "write" and isinstance(f, ast.Attribute) and len(n.args) == 2:
        hit = True
    if name == "update" and isinstance(f, ast.Attribute) and len(n.args) >= 2 \
            and isinstance(n.args[1], (ast.Lambda, ast.Name)):
        hit = True
    if name == "open" and len(n.args) >= 2 and isinstance(n.args[1], ast.Constant) \
            and isinstance(n.args[1].value, str) and set(n.args[1].value) & set("wax"):
        hit = True
    return name if hit else None


def _walk_order(item):
    """Sort key putting a directory's files before its subdirectories, as `os.walk` yields them."""
    parts = item[0].split("/")
    return [(1, d) for d in parts[:-1]] + [(0, parts[-1])]


def write_sites(root: str = SRC):
    """[(relpath, qualname, call, lineno)] for every write call site under `root`."""
    out = []
    # walk order (a directory's files, then its subdirectories) is what callers' lists kept
    for rel, p in sorted(_support.iter_files(root, _support.SHIPS), key=_walk_order):
        if not rel.endswith(".py"):
            continue
        with open(p, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())

        def visit(node, qual, rel=rel):
            for ch in ast.iter_child_nodes(node):
                if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    visit(ch, qual + [ch.name])
                    continue
                if isinstance(ch, ast.Call):
                    name = _is_write(ch)
                    if name:
                        out.append((rel, ".".join(qual) or "<module>", name, ch.lineno))
                visit(ch, qual)
        visit(tree, [])
    return out


def enclosing_functions(root: str = SRC):
    """{(relpath, qualname): sorted call names} — the unit the ledger classifies."""
    got = {}
    for rel, qual, name, _ln in write_sites(root):
        got.setdefault((rel, qual), set()).add(name)
    return {k: sorted(v) for k, v in got.items()}
