"""0.0.32 P0I (doc 115 §4.3, §7 item 4): one owner per DOM region — `FRESH-HAS-SIDE-EFFECTS` made general.

FR's guard (`test_fr_claim_box_once`) closed one instance: one function is the only door that clears one box. The
class is A REGION WITH TWO WRITERS. This guard reads every shipped `src/mokata/ide/static/**/*.js` (`vendor/` is
third-party and pinned, `test_p0i_classic_ledger.V1`) through `_js_lex` — `${…}` read as code — and derives the regions
from the registrations, never from a typed list:

  a COMPONENT FILE registers `panels: [{id, …}]` (or is imported by one). Its regions: `view-<id>` (the host),
  `panel-<id>` (ctx.side) and every id in that panel's `slots` (core markup it alone writes, ctx.slots).

  R0  every corpus file tokenizes; a file whose `register(` call holds a `panels` key yields a panel id
      (`cond ? [] : [{…}]` included) — a guard that cannot read a file reds, never skips.
  R1  a component reaches the page only through what it was given. `document` appears only as `typeof document` or
      `document.<m>`, m in DOCUMENT_OK (members that create nodes or read page-wide state and reach no region);
      `window` only as `typeof window` or `window.<m>`, m in WINDOW_OK; the identifiers in BANNED_NAMES (the core's
      `$` lookup, other global aliases) never; the members in BANNED_MEMBERS (upward traversal out of the host)
      never.
  R1b a listener on `window` or `document`, and a `liveHooks` subscription, sits lexically inside the component's
      `mount` — where it is created synchronously, so the e2e's zone counts it and `dispose()` can release it.
  R2  no other file looks a component's region up: `getElementById("x")`, `$("x")`, `querySelector("#x…")` with x a
      region of another file reds. A lookup whose argument STARTS with a `view-`/`panel-` literal but is computed
      reds outside the hosts' layout owners (registry.js creates them; app.js `setMode` sets their `hidden`).
  R3  a slot is claimed by one panel only, is never a panel's own section, and is an `id="…"` in index.html.

Stated limits (disclosed in the P0I report): a lookup computed with no `view-`/`panel-` literal in it is not
attributed; `closest(…)` is allowed (explain.js uses it on event targets inside its host) and could reach out.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os
import posixpath
import re
import unittest

import _js_lex
import _support

STATIC = os.path.join(_support.REPO, "src", "mokata", "ide", "static")

DOCUMENT_OK = {"createElement", "createElementNS", "createTextNode", "createDocumentFragment", "hidden",
               "visibilityState", "addEventListener", "removeEventListener"}
WINDOW_OK = {"MK", "mokataIDE", "confirm", "addEventListener", "removeEventListener"}
BANNED_NAMES = {"$", "globalThis", "self", "top", "parent", "frames"}
BANNED_MEMBERS = {"ownerDocument", "getRootNode", "defaultView", "parentNode", "parentElement", "previousSibling",
                  "nextSibling", "previousElementSibling", "nextElementSibling", "offsetParent", "$"}
LOOKUPS = {"getElementById", "$", "querySelector", "querySelectorAll"}
#: the hosts' layout owners: they create (registry.js) or show/hide (app.js setMode) a host, never write inside one
LAYOUT_OWNERS = {"registry.js", "app.js"}
HOST_PREFIXES = ("view-", "panel-", "#view-", "#panel-")


def _is(t, kind, value=None):
    return t is not None and t.kind == kind and (value is None or t.value == value)


def _at(toks, k):
    return toks[k] if 0 <= k < len(toks) else None


def _match(toks, k):
    """Index of the bracket closing the one at `k`."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    want, depth = pairs[toks[k].value], 0
    for j in range(k, len(toks)):
        t = toks[j]
        if t.kind == "punc" and t.value in pairs:
            depth += 1
        elif t.kind == "punc" and t.value in (")", "]", "}"):
            depth -= 1
            if depth == 0:
                return j
    raise ValueError("no closing bracket")


def _value_end(toks, k):
    """End (exclusive) of the property value starting at `k`: the next `,` or closing bracket at depth 0."""
    depth = 0
    for j in range(k, len(toks)):
        t = toks[j]
        if t.kind == "punc" and t.value in ("(", "[", "{"):
            depth += 1
        elif t.kind == "punc" and t.value in (")", "]", "}"):
            if depth == 0:
                return j
            depth -= 1
        elif t.kind == "punc" and t.value == "," and depth == 0:
            return j
    return len(toks)


def _function_body(toks, name):
    """(start, end) token span of `function name(...) {…}` in the file, or None."""
    for k, t in enumerate(toks):
        if _is(t, "name", "function") and _is(_at(toks, k + 1), "name", name) and _is(_at(toks, k + 2), "punc", "("):
            j = _match(toks, k + 2) + 1
            if _is(_at(toks, j), "punc", "{"):
                return (j, _match(toks, j))
    return None


def panels_of(toks):
    """[{id, slots, mount: (start, end) | None}] for every panel object in every `register(` call's `panels`
    value, plus whether a `panels` key was seen at all."""
    out, seen = [], False
    for k, t in enumerate(toks):
        if not (_is(t, "name", "register") and _is(_at(toks, k + 1), "punc", "(")):
            continue
        end = _match(toks, k + 1)
        for j in range(k + 2, end):
            if not (_is(toks[j], "name", "panels") and _is(_at(toks, j + 1), "punc", ":")):
                continue
            seen = True
            v0, v1 = j + 2, _value_end(toks, j + 2)
            depth = 0
            for a in range(v0, v1):
                x = toks[a]
                if x.kind == "punc" and x.value in ("(", "[", "{"):
                    depth += 1
                    if x.value == "{" and depth == 2 and _is(toks[a - 1], "punc", "[") or (
                            x.value == "{" and depth == 2 and _is(toks[a - 1], "punc", ",")):
                        out.append(_object(toks, a, _match(toks, a)))
                elif x.kind == "punc" and x.value in (")", "]", "}"):
                    depth -= 1
    return out, seen


def _object(toks, a, b):
    """A panel object literal's id, slots and mount span (tokens a..b, the braces)."""
    rec = {"id": None, "slots": [], "mount": None}
    depth = 0
    k = a
    while k < b:
        t = toks[k]
        if t.kind == "punc" and t.value in ("(", "[", "{"):
            depth += 1
        elif t.kind == "punc" and t.value in (")", "]", "}"):
            depth -= 1
        elif depth == 1 and t.kind == "name" and (_is(toks[k - 1], "punc", "{") or _is(toks[k - 1], "punc", ",")):
            nxt = _at(toks, k + 1)
            if t.value == "id" and _is(nxt, "punc", ":") and _is(_at(toks, k + 2), "str"):
                rec["id"] = toks[k + 2].value
            elif t.value == "slots" and _is(nxt, "punc", ":") and _is(_at(toks, k + 2), "punc", "["):
                e = _match(toks, k + 2)
                rec["slots"] = [x.value for x in toks[k + 3:e] if x.kind == "str"]
            elif t.value == "mount" and _is(nxt, "punc", "("):                      # mount(host, ctx) {…}
                body = _match(toks, k + 1) + 1
                rec["mount"] = (body, _match(toks, body))
            elif t.value == "mount" and (_is(nxt, "punc", ",") or _is(nxt, "punc", "}")):   # shorthand: a function
                rec["mount"] = ("named", "mount")
            elif t.value == "mount" and _is(nxt, "punc", ":") and _is(_at(toks, k + 2), "name"):
                rec["mount"] = ("named", toks[k + 2].value)
        k += 1
    return rec


def imports_of(rel, toks):
    out = []
    for k, t in enumerate(toks):
        if _is(t, "name", "import") and not _is(_at(toks, k - 1), "punc", "."):
            for j in range(k + 1, min(len(toks), k + 64)):
                if toks[j].kind == "str":
                    spec = toks[j].value
                    if spec.startswith("."):
                        out.append(posixpath.normpath(posixpath.join(posixpath.dirname(rel), spec)))
                    break
                if _is(toks[j], "punc", ";") or _is(toks[j], "punc", "("):
                    break
    return out


def analyse(files, html_ids):
    """`files` = {rel under static/: text}; `html_ids` = the ids index.html holds. Returns (regions, problems):
    regions = {region id: owner rel}."""
    probs, toks, comps = [], {}, {}
    for rel, text in sorted(files.items()):
        try:
            toks[rel] = _js_lex.tokens(text)
        except ValueError as exc:
            probs.append("R0 %s: the guard cannot read it (%s)" % (rel, exc))
    for rel, ts in toks.items():
        pans, seen = panels_of(ts)
        ids = [p for p in pans if p["id"]]
        if seen and not ids:
            probs.append("R0 %s registers panels the guard cannot read (no `id: \"…\"`)" % rel)
        if ids:
            comps[rel] = ids
    # a file a component imports is a component file too (transitively)
    component_files = set(comps)
    frontier = list(component_files)
    while frontier:
        rel = frontier.pop()
        for dep in imports_of(rel, toks.get(rel, [])):
            if dep in toks and dep not in component_files:
                component_files.add(dep)
                frontier.append(dep)
    regions, hosts = {}, set()
    for rel, pans in comps.items():
        for p in pans:
            for r in ("view-" + p["id"], "panel-" + p["id"]):
                regions[r] = rel
                hosts.add(r)
    for rel, pans in comps.items():
        for p in pans:
            for s in p["slots"]:
                if s in hosts:
                    probs.append("R3 %s: slot %r is a panel's own section" % (rel, s))
                elif s in regions:
                    probs.append("R3 slot %r is claimed twice: by %s and by %s" % (s, regions[s], rel))
                else:
                    regions[s] = rel
                if s not in html_ids:
                    probs.append("R3 %s: slot %r is not an id in index.html" % (rel, s))
    for rel in sorted(component_files):
        probs += _r1(rel, toks[rel], comps.get(rel, []))
    for rel, ts in toks.items():
        probs += _r2(rel, ts, regions)
    return regions, probs


def _r1(rel, ts, pans):
    out = []
    for k, t in enumerate(ts):
        if t.kind != "name":
            continue
        prev, nxt, nxt2 = _at(ts, k - 1), _at(ts, k + 1), _at(ts, k + 2)
        member = _is(prev, "punc", ".") or _is(prev, "punc", "?.")
        where = "%s:%d" % (rel, t.line)
        if member and t.value in BANNED_MEMBERS:
            out.append("R1 %s: .%s reaches outside the component's host" % (where, t.value))
        if member or (_is(nxt, "punc", ":") and (_is(prev, "punc", "{") or _is(prev, "punc", ","))):
            continue                                                   # a member name or an object key
        if t.value in BANNED_NAMES:
            out.append("R1 %s: `%s` reaches the page around the component's host" % (where, t.value))
        for glob, ok in (("document", DOCUMENT_OK), ("window", WINDOW_OK)):
            if t.value != glob or _is(prev, "name", "typeof"):
                continue
            if not (_is(nxt, "punc", ".") and _is(nxt2, "name") and nxt2.value in ok):
                got = nxt2.value if _is(nxt, "punc", ".") and nxt2 is not None else "(bare)"
                out.append("R1 %s: %s.%s — a component writes only inside host, ctx.side and ctx.slots"
                           % (where, glob, got))
    spans = []
    for p in pans:
        m = p["mount"]
        if m and m[0] == "named":
            m = _function_body(ts, m[1])
        if m:
            spans.append(m)
    for k, t in enumerate(ts):
        global_listener = (t.kind == "name" and t.value in ("window", "document")
                           and _is(_at(ts, k + 1), "punc", ".") and _is(_at(ts, k + 2), "name", "addEventListener"))
        hook = t.kind == "name" and t.value == "liveHooks"
        if (global_listener or hook) and not any(a < k < b for a, b in spans):
            out.append("R1b %s:%d: %s outside mount — dispose() cannot release it, and the e2e cannot count it"
                       % (rel, t.line, "a liveHooks subscription" if hook else t.value + ".addEventListener"))
    return out


def _r2(rel, ts, regions):
    out = []
    for k, t in enumerate(ts):
        if not (t.kind == "name" and t.value in LOOKUPS and _is(_at(ts, k + 1), "punc", "(")):
            continue
        arg, close = _at(ts, k + 2), _at(ts, k + 3)
        if arg is None or arg.kind not in ("str", "tpl"):
            continue
        literal = arg.kind == "str" and _is(close, "punc", ")")
        text = arg.value
        if literal:
            rid = text[1:] if t.value.startswith("querySelector") and text.startswith("#") else text
            rid = re.split(r"[\s.:\[>+~,]", rid, 1)[0] if t.value.startswith("querySelector") else rid
            owner = regions.get(rid)
            if owner and owner != rel and rel != "registry.js":
                out.append("R2 %s:%d: looks up %r, a region of %s — its one writer" % (rel, t.line, rid, owner))
        elif text.startswith(HOST_PREFIXES) and rel not in LAYOUT_OWNERS:
            out.append("R2 %s:%d: computes a host id (%r…) — only the layout owners may" % (rel, t.line, text))
    return out


def _real():
    files = {}
    for rel, ab in _support.iter_files(STATIC, corpus=_support.SHIPS):
        if rel.endswith(".js") and not rel.startswith("vendor/"):
            with open(ab, encoding="utf-8") as fh:
                files[rel] = fh.read()
    with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as fh:
        ids = set(re.findall(r'\bid="([^"]+)"', fh.read()))
    return files, ids


class R_TheRealTree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        files, ids = _real()
        cls.regions, cls.problems = analyse(files, ids)
        cls.files = files

    def test_r0_r3_no_region_has_a_second_writer(self):
        self.assertEqual([], self.problems)

    def test_the_derivation_finds_every_registered_panel(self):
        """Every file that registers a panel is a component file with its host region (derived both ways: a
        `panels` key the derivation missed would be R0)."""
        owners = {v for k, v in self.regions.items() if k.startswith("view-")}
        self.assertTrue(owners, "no component found: the guard graded nothing")
        for rel, text in self.files.items():
            ts = _js_lex.tokens(text)
            calls = any(_is(t, "name", "register") and _is(_at(ts, k - 1), "punc", ".") for k, t in enumerate(ts))
            keyed = any(_is(t, "name", "panels") and _is(_at(ts, k + 1), "punc", ":") for k, t in enumerate(ts))
            if calls and keyed:
                self.assertIn(rel, owners, rel)


HTML = {"slot-a", "slot-b", "core-x"}
COMP = '''(function () {
  function mount(host, ctx) {
    const b = ctx.slots["slot-a"]; b.onclick = go;
    window.addEventListener("focus", f);
    return { dispose() { window.removeEventListener("focus", f); } };
  }
  function go() { const n = document.createElement("p"); n.textContent = "x"; }
  function f() {}
  window.mokataIDE.register({ id: "c", panels: typeof document.createElement !== "function" ? [] : [{
    id: "comp", title: "C", tab: "review", slots: ["slot-a"], mount }] });
})();
'''
CORE = '''function paint() { $("core-x").textContent = "y"; for (const v of VIEWS) $("view-" + v.id).hidden = true; }'''


class R_PlantedCorpora(unittest.TestCase):
    def grade(self, **extra):
        files = {"features/comp.js": COMP, "app.js": CORE}
        files.update(extra)
        return analyse(files, HTML)

    def assertRed(self, probs, *words):
        self.assertTrue(any(all(w in p for w in words) for p in probs), probs)

    def test_clean_plant_is_green_and_derived(self):
        regions, probs = self.grade()
        self.assertEqual([], probs)
        self.assertEqual({"view-comp": "features/comp.js", "panel-comp": "features/comp.js",
                          "slot-a": "features/comp.js"}, regions)

    def test_r2_a_core_file_writes_into_a_components_slot(self):
        _, p = self.grade(**{"app.js": CORE + '\n$("slot-a").textContent = "two writers";'})
        self.assertRed(p, "R2 app.js", "'slot-a'")

    def test_r2_another_feature_writes_into_a_components_host(self):
        _, p = self.grade(**{"features/other.js": 'document.getElementById("view-comp").append(x);'})
        self.assertRed(p, "R2 features/other.js", "'view-comp'")

    def test_r2_query_selector_and_a_lookup_hidden_in_a_template(self):
        _, p = self.grade(**{"features/o.js": 'const s = `${document.querySelector("#panel-comp .row").remove()}`;'})
        self.assertRed(p, "R2 features/o.js", "'panel-comp'")

    def test_r2_a_computed_host_id_outside_the_layout_owners(self):
        _, p = self.grade(**{"features/o.js": 'MK.$("view-" + id).replaceChildren();'})
        self.assertRed(p, "R2 features/o.js", "computes a host id")

    def test_r1_a_component_looks_up_a_core_region(self):
        _, p = self.grade(**{"features/comp.js": COMP.replace(
            "function f() {}", 'function f() { document.getElementById("core-x").hidden = true; }')})
        self.assertRed(p, "R1 features/comp.js", "document.getElementById")

    def test_r1_aliases_body_bare_document_and_upward_traversal(self):
        for plant, words in (("MK.$(\"core-x\").remove();", "reaches outside"),
                             ("const d = document; d.body.append(1);", "document.(bare)"),
                             ("document.body.append(1);", "document.body"),
                             ("globalThis.document.title = 1;", "`globalThis`"),
                             ("window.document.title = 1;", "window.document"),
                             ("ctx.slots['slot-a'].parentNode.append(1);", ".parentNode"),
                             ("window.onresize = f;", "window.onresize")):
            with self.subTest(plant):
                _, p = self.grade(**{"features/comp.js": COMP.replace("function f() {}",
                                                                      "function f() { %s }" % plant)})
                self.assertRed(p, "R1", words)

    def test_r1b_a_global_listener_outside_mount(self):
        _, p = self.grade(**{"features/comp.js": COMP.replace(
            "function f() {}", 'function f() {}\n  document.addEventListener("visibilitychange", f);')})
        self.assertRed(p, "R1b features/comp.js", "document.addEventListener outside mount")

    def test_r1b_a_live_hook_outside_mount(self):
        _, p = self.grade(**{"features/comp.js": COMP.replace(
            "function f() {}", "function f() {}\n  MK.liveHooks.push(f);")})
        self.assertRed(p, "R1b", "liveHooks")

    def test_r1_reaches_a_helper_the_component_imports(self):
        mod = COMP.replace("(function () {", 'import { h } from "./helper.js";\n(function () {')
        _, p = self.grade(**{"features/comp.js": mod, "features/helper.js": 'export function h() { document.body.x = 1; }'})
        self.assertRed(p, "R1 features/helper.js", "document.body")

    def test_r3_slots_one_owner_real_markup_never_a_section(self):
        two = COMP.replace('id: "c"', 'id: "c2"').replace('id: "comp"', 'id: "comp2"')
        _, p = self.grade(**{"features/two.js": two})
        self.assertRed(p, "R3 slot 'slot-a' is claimed twice")
        _, p = self.grade(**{"features/comp.js": COMP.replace('slots: ["slot-a"]', 'slots: ["nowhere"]')})
        self.assertRed(p, "R3", "'nowhere' is not an id in index.html")
        _, p = self.grade(**{"features/comp.js": COMP.replace('slots: ["slot-a"]', 'slots: ["view-comp"]')})
        self.assertRed(p, "R3", "own section")

    def test_r0_unreadable_and_unparseable_panels_red(self):
        _, p = self.grade(**{"features/bad.js": "function f() {"})
        self.assertRed(p, "R0 features/bad.js", "cannot read")
        _, p = self.grade(**{"features/odd.js": "mokataIDE.register({ id: 'o', panels: makePanels() });"})
        self.assertRed(p, "R0 features/odd.js", "cannot read")


if __name__ == "__main__":
    unittest.main()
