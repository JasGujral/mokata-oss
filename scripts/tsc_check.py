#!/usr/bin/env python3
"""Type-check the IDE front end with the pinned TypeScript (0.0.32 P0I, doc 115 §4.2 and §7 item 1).

    python scripts/tsc_check.py              check the derived set; exit 1 on a type error
    python scripts/tsc_check.py --list       print the derived set, one path per line
    python scripts/tsc_check.py --prove-red  plant a type error in each checked .js file in turn (in a temp copy)
                                             and exit 1 unless tsc reds on every plant, naming that file

THE SET IS DERIVED, never typed: every first-party `src/mokata/ide/static/**/*.js` (not `vendor/`) whose first line is
`// @ts-check`, plus every `src/mokata/ide/static/types/**/*.d.ts`, from git (tracked + untracked-not-ignored: what the
mirror would ship). THE CHECKER IS PINNED: `requirements/tsc/package-lock.json` holds one exact `typescript` and its
sha512, installed with `npm ci --ignore-scripts --prefix requirements/tsc` (CI only — users never need Node, doc 115
§2). Exit 2 when the checker is absent or the set is empty: a check that checked nothing never reads green.

`--prove-red` runs on every CI run, not once: a config that stopped checking JS would pass the plain check and fail
here.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = "src/mokata/ide/static"
TYPES = STATIC + "/types/"
VENDOR = STATIC + "/vendor/"
HEADER = "// @ts-check"
TSC = os.path.join("requirements", "tsc", "node_modules", "typescript", "bin", "tsc")
PLANT = '\n/** @type {number} */\nconst __p0i_planted_type_error = "a string, not a number";\n'

#: the compiler options — the ONE place they are set (no duplicate CLI flag, so turning one off here is not masked);
#: `files` is filled with the derived set. `types: []` keeps any @types package out.
OPTIONS = {
    "target": "es2022",
    "lib": ["es2022", "dom", "dom.iterable"],
    "allowJs": True,
    "checkJs": True,
    "noEmit": True,
    "strict": True,
    "skipLibCheck": False,
    "types": [],
    "forceConsistentCasingInFileNames": True,
}


def shipped(root):
    """Every file under STATIC that git tracks or would ship (untracked, not ignored), posix-relative."""
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", STATIC],
                         cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout
    return sorted({p for p in out.decode("utf-8").split("\0") if p and os.path.isfile(os.path.join(root, p))})


def first_line(path):
    with open(path, encoding="utf-8") as fh:
        return fh.readline().rstrip("\r\n").lstrip("\ufeff")


def checked_set(root, rels):
    """The derived set from a list of posix-relative paths under `root`."""
    out = []
    for rel in rels:
        if rel.startswith(VENDOR):
            continue
        if rel.startswith(TYPES) and rel.endswith(".d.ts"):
            out.append(rel)
        elif rel.endswith(".js") and first_line(os.path.join(root, rel)).strip() == HEADER:
            out.append(rel)
    return sorted(out)


def tsc_argv(root):
    tsc = os.path.join(root, TSC)
    node = shutil.which("node")
    if not node or not os.path.isfile(tsc):
        return None
    return [node, tsc]


def run_tsc(argv, base, files, extra=()):
    """Run tsc over `files` (relative to `base`) through a temporary tsconfig written OUTSIDE the repo. Returns
    (rc, output)."""
    with tempfile.TemporaryDirectory(prefix="mokata-tsc-") as tmp:
        cfg = os.path.join(tmp, "tsconfig.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"compilerOptions": OPTIONS, "files": [os.path.join(base, f) for f in files]}, fh, indent=1)
        p = subprocess.run(argv + ["--pretty", "false", "-p", cfg] + list(extra),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return p.returncode, p.stdout.decode("utf-8", "replace")


def strays(argv, root, files):
    """First-party static files tsc would read that are NOT in the derived set (an import pulls a file in, and
    `checkJs` would check it): the set tsc checks must be exactly the derived one."""
    rc, text = run_tsc(argv, root, files, extra=["--listFilesOnly"])
    if rc != 0:
        return ["tsc --listFilesOnly failed (rc %d):\n%s" % (rc, text)]
    static = os.path.realpath(os.path.join(root, STATIC)) + os.sep
    want = {os.path.realpath(os.path.join(root, f)) for f in files}
    seen = {os.path.realpath(ln.strip()) for ln in text.splitlines() if ln.strip()}
    return sorted("tsc reads %s, which is not in the derived set" % os.path.relpath(f, root)
                  for f in seen if f.startswith(static) and f not in want)


def prove_red(argv, root, files):
    """Plant a type error in each checked .js file in turn; every plant must red and be named. Returns problems."""
    problems = []
    js = [f for f in files if f.endswith(".js")]
    if not js:
        return ["no checked .js file to plant in: the set holds only declarations"]
    for victim in js:
        with tempfile.TemporaryDirectory(prefix="mokata-tsc-plant-") as tree:
            for f in files:
                dst = os.path.join(tree, f)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(os.path.join(root, f), dst)
            with open(os.path.join(tree, victim), "a", encoding="utf-8") as fh:
                fh.write(PLANT)
            rc, text = run_tsc(argv, tree, files)
            named = any(victim.replace("/", os.sep) in ln or victim in ln for ln in text.splitlines()
                        if "TS2322" in ln)
            if rc == 0 or not named:
                problems.append("%s: a planted type error did not red the check (rc %d)\n%s" % (victim, rc, text))
    return problems


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    root = ROOT
    files = checked_set(root, shipped(root))
    if args == ["--list"]:
        print("\n".join(files))
        return 0
    if args not in ([], ["--prove-red"]):
        print(__doc__.split("\n\n")[0], file=sys.stderr)
        return 2
    if not files:
        print("tsc_check: the derived set is empty — nothing would be checked", file=sys.stderr)
        return 2
    tsc = tsc_argv(root)
    if tsc is None:
        print("tsc_check: no pinned TypeScript at %s (or no node on PATH) — run "
              "`npm ci --ignore-scripts --prefix requirements/tsc`" % TSC, file=sys.stderr)
        return 2
    if args == ["--prove-red"]:
        problems = prove_red(tsc, root, files)
        for p in problems:
            print(p, file=sys.stderr)
        if not problems:
            print("tsc_check: a planted type error reds the check in each of %d checked file(s)"
                  % len([f for f in files if f.endswith(".js")]))
        return 1 if problems else 0
    extra = strays(tsc, root, files)
    for p in extra:
        print(p, file=sys.stderr)
    if extra:
        return 1
    rc, text = run_tsc(tsc, root, files)
    sys.stdout.write(text)
    print("tsc_check: %d file(s) checked — %s" % (len(files), "clean" if rc == 0 else "TYPE ERRORS"))
    return 0 if rc == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
