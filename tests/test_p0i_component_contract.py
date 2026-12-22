"""0.0.32 P0I (doc 115 §4.3, §7 item 3): the registry's ONE component contract, refused in any other shape.

  K1  register() refuses — atomically, naming the feature — a panel with no mount, a mount that returns no
      {dispose} or a non-function update, a mount that throws, the old `onShow` key, a slot another panel claims,
      a slot that is a panel's own section, and a slot the page does not hold. Nothing of a refused feature is
      added: no command, no view, no section left in the page, and what was mounted is disposed.
  K2  the lifecycle: mount(host, ctx) gets its host, its side (or null) and its claimed slots; a view shown calls
      update({shown: true}) only while mounted; unmount disposes once and empties host and side (never a slot);
      mount mounts again into the same host.
  K3  unmount twice, mount twice and an unknown id are refused.

Driven through node over registry.js with a small fake DOM (the browser half is the e2e
`tests/e2e_ide/test_p0i_component_dispose.py`).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import json
import os
import shutil
import subprocess
import unittest

import _support

REGISTRY = os.path.join(_support.REPO, "src", "mokata", "ide", "static", "registry.js")

PRELUDE = r"""
globalThis.window = globalThis;
const byId = {};
let made = 0;
function node(tag) {
  const n = { tag, n: ++made, dataset: {}, style: {}, children: [], hidden: false, attrs: {}, removed: false, _id: "",
    get id() { return n._id; }, set id(v) { n._id = v; byId[v] = n; },
    setAttribute(k, v) { n.attrs[k] = v; }, append(...k) { n.children.push(...k); }, addEventListener() {},
    remove() { n.removed = true; if (byId[n._id] === n) delete byId[n._id]; },
    replaceChildren(...k) { n.children = k; } };
  return n;
}
const left = node("aside"); left.id = "left";
const center = node("main");
for (const s of ["slot-a", "slot-b"]) { const e = node("div"); e.id = s; e.children.push("core text"); }
globalThis.document = { body: {}, addEventListener() {}, createElement: node,
  querySelector: (s) => (s === "main.center" ? center : null), getElementById: (id) => byId[id] || null };
globalThis.MK = { VIEWS: [{ id: "review", tab: "review" }] };
"""


def _node(body):
    with open(REGISTRY, encoding="utf-8") as fh:
        js = PRELUDE + fh.read() + "\n" + body
    p = subprocess.run(_support.node_argv(js), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       stdin=subprocess.DEVNULL)
    if p.returncode:
        raise AssertionError(p.stderr.decode("utf-8", "replace"))
    return json.loads(p.stdout.decode("utf-8"))


@unittest.skipUnless(shutil.which("node"), "node is not on PATH")
class K1_RefusedAtomically(unittest.TestCase):
    CASES = r"""
const log = [];
const good = (id) => ({ id, title: id, tab: "review", side: true,
  mount(host, ctx) { log.push("mount " + id); return { dispose() { log.push("dispose " + id); } }; } });
const out = {};
function attempt(name, spec) {
  const before = { views: MK.VIEWS.length, kids: center.children.filter((c) => !c.removed).length,
                   side: left.children.filter((c) => !c.removed).length };
  try { mokataIDE.register(spec); out[name] = "accepted"; }
  catch (e) {
    out[name] = { msg: e.message,
      clean: !mokataIDE.features().includes(spec.id) && !mokataIDE.commands().some((c) => c.feature === spec.id)
             && MK.VIEWS.length === before.views
             && center.children.filter((c) => !c.removed).length === before.kids
             && left.children.filter((c) => !c.removed).length === before.side };
  }
}
const cmd = (f) => [{ id: f + ".c", title: f, run() {} }];
attempt("nomount", { id: "f1", commands: cmd("f1"), panels: [{ id: "p1", title: "P", tab: "review" }] });
attempt("noreturn", { id: "f2", commands: cmd("f2"), panels: [{ id: "p2", title: "P", tab: "review", mount() {} }] });
attempt("nodispose", { id: "f3", commands: cmd("f3"), panels: [{ id: "p3", title: "P", tab: "review", mount() { return { update() {} }; } }] });
attempt("badupdate", { id: "f4", commands: cmd("f4"), panels: [{ id: "p4", title: "P", tab: "review", mount() { return { update: 1, dispose() {} }; } }] });
attempt("onshow", { id: "f5", commands: cmd("f5"), panels: [{ ...good("p5"), onShow() {} }] });
attempt("throws", { id: "f6", commands: cmd("f6"), panels: [good("p6a"), { id: "p6b", title: "P", tab: "review", mount() { throw new Error("boom"); } }] });
out.throwsLog = log.slice();
attempt("missingslot", { id: "f7", panels: [{ ...good("p7"), slots: ["nowhere"] }] });
attempt("hostslot", { id: "f8", panels: [{ ...good("p8"), slots: ["view-review"] }] });
attempt("ownhost", { id: "f8b", panels: [{ ...good("p8b"), slots: ["panel-p8b"] }] });
attempt("ok", { id: "f9", panels: [{ ...good("p9"), slots: ["slot-a"] }] });
attempt("twice", { id: "f10", panels: [{ ...good("p10"), slots: ["slot-a"] }] });
attempt("twiceInOne", { id: "f11", panels: [{ ...good("p11a"), slots: ["slot-b"] }, { ...good("p11b"), slots: ["slot-b"] }] });
attempt("badslots", { id: "f12", panels: [{ ...good("p12"), slots: "slot-b" }] });
process.stdout.write(JSON.stringify(out));
"""

    @classmethod
    def setUpClass(cls):
        cls.o = _node(cls.CASES)

    def refused(self, name, words):
        got = self.o[name]
        self.assertIsInstance(got, dict, "%s was accepted" % name)
        self.assertIn(words, got["msg"])
        self.assertTrue(got["clean"], "%s left something behind: %r" % (name, got))

    def test_k1_no_mount(self):
        self.refused("nomount", 'panel "p1" needs mount(host, ctx)')

    def test_k1_mount_returns_nothing_or_no_dispose(self):
        self.refused("noreturn", "dispose is required")
        self.refused("nodispose", "dispose is required")

    def test_k1_update_is_a_function_when_present(self):
        self.refused("badupdate", "dispose is required")

    def test_k1_onShow_is_gone_no_shim(self):
        self.refused("onshow", "has onShow")

    def test_k1_a_throwing_mount_disposes_what_was_mounted(self):
        self.refused("throws", "boom")
        self.assertEqual(["mount p6a", "dispose p6a"], self.o["throwsLog"])

    def test_k1_slots_one_owner_a_real_element_never_a_section(self):
        self.refused("missingslot", 'claims slot "nowhere", which the page does not hold')
        self.refused("hostslot", 'slot "view-review" is a panel\'s own section')
        self.refused("ownhost", 'slot "panel-p8b" is a panel\'s own section')
        self.assertEqual("accepted", self.o["ok"])
        self.refused("twice", 'slot "slot-a" is taken: by panel "p9"')
        self.refused("twiceInOne", 'slot "slot-b" is taken: by panel "p11a"')
        self.refused("badslots", "slots must be a list")


@unittest.skipUnless(shutil.which("node"), "node is not on PATH")
class K2_K3_TheLifecycle(unittest.TestCase):
    CASES = r"""
const log = [];
let seen = null;
mokataIDE.register({ id: "life", panels: [{ id: "life", title: "Life", tab: "review", slots: ["slot-b"],
  mount(host, ctx) {
    seen = { host: host.id, side: ctx.side, slots: Object.keys(ctx.slots), slotText: ctx.slots["slot-b"].children,
             panel: ctx.panel };
    host.append("component text");
    log.push("mount");
    return { update(s) { log.push("update " + JSON.stringify(s)); }, dispose() { log.push("dispose"); } };
  } }] });
const out = { seen, info: mokataIDE.panels().find((p) => p.id === "life") };
MK.onModeFeatures("life");
mokataIDE.unmount("life");
const host = document.getElementById("view-life");
out.afterUnmount = { kids: host.children.length, slot: document.getElementById("slot-b").children,
                     mounted: mokataIDE.panels().find((p) => p.id === "life").mounted };
MK.onModeFeatures("life");                       // shown while unmounted: no update
const refuse = (f) => { try { f(); return "accepted"; } catch (e) { return e.message; } };
out.unmountTwice = refuse(() => mokataIDE.unmount("life"));
mokataIDE.mount("life");
out.remountHost = seen.host;
out.mountTwice = refuse(() => mokataIDE.mount("life"));
out.unknown = [refuse(() => mokataIDE.mount("nope")), refuse(() => mokataIDE.unmount("nope"))];
out.log = log;
process.stdout.write(JSON.stringify(out));
"""

    @classmethod
    def setUpClass(cls):
        cls.o = _node(cls.CASES)

    def test_k2_mount_gets_its_host_no_side_and_its_slots(self):
        s = self.o["seen"]
        self.assertEqual("view-life", s["host"])
        self.assertIsNone(s["side"])
        self.assertEqual(["slot-b"], s["slots"])
        self.assertEqual({"id": "life", "title": "Life", "tab": "review"}, s["panel"])
        self.assertEqual(["slot-b"], self.o["info"]["slots"])
        self.assertTrue(self.o["info"]["mounted"])

    def test_k2_update_runs_on_show_only_while_mounted_and_dispose_once(self):
        self.assertEqual(["mount", 'update {"shown":true}', "dispose", "mount"], self.o["log"])

    def test_k2_unmount_empties_the_host_and_never_the_slot(self):
        a = self.o["afterUnmount"]
        self.assertEqual(0, a["kids"])
        self.assertEqual(["core text"], a["slot"])
        self.assertFalse(a["mounted"])
        self.assertEqual("view-life", self.o["remountHost"])

    def test_k3_double_and_unknown_are_refused(self):
        self.assertIn("is not mounted", self.o["unmountTwice"])
        self.assertIn("is already mounted", self.o["mountTwice"])
        self.assertEqual(['no panel "nope"', 'no panel "nope"'], self.o["unknown"])


if __name__ == "__main__":
    unittest.main()
