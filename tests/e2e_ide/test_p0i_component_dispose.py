"""0.0.32 P0I (doc 115 §4.3, §7 item 3): a component mounted and unmounted leaves nothing live — measured.

The page is instrumented from the test (never a product-side hook): `EventTarget.prototype.addEventListener` /
`removeEventListener` (with `{once}` and `{signal}`), `setTimeout`/`setInterval`/`requestAnimationFrame` and their
clears, the `ResizeObserver`/`MutationObserver`/`IntersectionObserver` `observe`/`disconnect`, and `EventSource`,
`WebSocket`, `Worker`, `BroadcastChannel` until `close`/`terminate`. Whatever is created while the test's ZONE is open
is tagged, and so is whatever a tagged resource's callback creates later (the zone follows the callbacks). `fetch` is
counted in flight, so the test waits for the component's reads to settle — on an event, never a sleep.

For EVERY panel the registry holds (`mokataIDE.panels()`, derived): show it, unmount it, open the zone, mount it and
send it `update({shown: true})`, close the zone, let its reads settle, unmount it — and then ZERO tagged resources may
be live (a listener counts while its target is not a node or is a connected one), `MK.liveHooks` and the jobs
subscriptions are back to their count, and the page has no console error. The panel is mounted again afterwards.
A planted leaky panel proves the counter sees each kind (so a green is not a blind one).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import re
import time

import _harness as H

INSTRUMENT = r"""() => {
  if (window.__p0i) return true;
  const Z = window.__p0i = { zone: 0, live: new Map(), made: {}, inflight: 0, seq: 0 };
  const note = (z) => { Z.made[z] = (Z.made[z] || 0) + 1; };
  const inZone = (fn, z) => (typeof fn !== "function" || !z) ? fn : function (...a) {
    const prev = Z.zone; Z.zone = z;
    try { return fn.apply(this, a); } finally { Z.zone = prev; }
  };
  const name = (t) => t === window ? "window" : t === document ? "document"
    : (t && t.constructor && t.constructor.name) + (t && t.id ? "#" + t.id : "");
  // listeners
  const aEL = EventTarget.prototype.addEventListener, rEL = EventTarget.prototype.removeEventListener;
  const regs = [];
  EventTarget.prototype.addEventListener = function (type, fn, opt) {
    const z = Z.zone;
    if (!z || !fn) return aEL.call(this, type, fn, opt);
    const capture = typeof opt === "boolean" ? opt : !!(opt && opt.capture);
    if (regs.some((r) => r.target === this && r.type === type && r.fn === fn && r.capture === capture)) return;
    const key = "L" + (++Z.seq);
    const target = this;
    let wrapped = inZone(fn, z);
    if (opt && typeof opt === "object" && opt.once) {
      const inner = wrapped;
      wrapped = function (...a) { forget(); return inner.apply(this, a); };
    }
    const reg = { target, type, fn, capture, wrapped, key };
    const forget = () => { Z.live.delete(key); const i = regs.indexOf(reg); if (i >= 0) regs.splice(i, 1); };
    regs.push(reg);
    Z.live.set(key, { kind: "listener", what: type + " on " + name(target), z, target });
    note(z);
    if (opt && typeof opt === "object" && opt.signal) aEL.call(opt.signal, "abort", forget);   // the counter's own: untagged
    return aEL.call(this, type, typeof fn === "function" ? wrapped : fn, opt);
  };
  EventTarget.prototype.removeEventListener = function (type, fn, opt) {
    const capture = typeof opt === "boolean" ? opt : !!(opt && opt.capture);
    const i = regs.findIndex((r) => r.target === this && r.type === type && r.fn === fn && r.capture === capture);
    if (i < 0) return rEL.call(this, type, fn, opt);
    const r = regs.splice(i, 1)[0];
    Z.live.delete(r.key);
    return rEL.call(this, type, typeof fn === "function" ? r.wrapped : fn, opt);
  };
  // timers
  for (const [set, clear, kind, once] of [["setTimeout", "clearTimeout", "timeout", true],
                                          ["setInterval", "clearInterval", "interval", false],
                                          ["requestAnimationFrame", "cancelAnimationFrame", "frame", true]]) {
    const S = window[set], C = window[clear];
    window[set] = function (fn, ...rest) {
      const z = Z.zone;
      if (!z) return S.call(window, fn, ...rest);
      let id = 0;
      const run = inZone(fn, z);
      id = S.call(window, function (...a) { if (once) Z.live.delete(kind + id); return run.apply(this, a); }, ...rest);
      Z.live.set(kind + id, { kind, what: kind + " " + id, z });
      note(z);
      return id;
    };
    window[clear] = function (id) { Z.live.delete(kind + id); return C.call(window, id); };
  }
  // observers and long-lived connections
  for (const N of ["ResizeObserver", "MutationObserver", "IntersectionObserver"]) {
    const O = window[N];
    if (!O) continue;
    window[N] = class extends O {
      constructor(cb, ...rest) { const z = Z.zone; super(inZone(cb, z), ...rest); this.__z = z; this.__k = "O" + (++Z.seq); }
      observe(...a) { if (this.__z) { Z.live.set(this.__k, { kind: "observer", what: N, z: this.__z }); note(this.__z); } return super.observe(...a); }
      disconnect() { Z.live.delete(this.__k); return super.disconnect(); }
    };
  }
  for (const [N, end] of [["EventSource", "close"], ["WebSocket", "close"], ["Worker", "terminate"], ["BroadcastChannel", "close"]]) {
    const O = window[N];
    if (!O) continue;
    window[N] = class extends O {
      constructor(...a) {
        super(...a);
        const z = Z.zone;
        this.__k = "C" + (++Z.seq);
        if (z) { Z.live.set(this.__k, { kind: "connection", what: N, z }); note(z); }
      }
      [end](...a) { Z.live.delete(this.__k); return super[end](...a); }
    };
    Object.defineProperty(window[N], "name", { value: N });   // a stream made after this still names itself
  }
  // reads in flight (MK.api is fetch): what "settled" waits on
  const F = window.fetch;
  window.fetch = function (...a) {
    Z.inflight++;
    return F.apply(window, a).finally(() => { Z.inflight--; });
  };
  Z.report = (z) => [...Z.live.values()].filter((r) => r.z === z && !(r.kind === "listener" && r.target instanceof Node
    && !r.target.isConnected)).map((r) => r.kind + ": " + r.what);
  // every `on<event>` handler set on the core elements a panel claimed (slots from `mokataIDE.panels()`, derived): a
  // component that assigns `el.onclick = f` attaches a handler the listener counter cannot see, and dispose clears it
  Z.handlers = (id) => {
    const out = [];
    for (const sid of window.mokataIDE.panels().find((p) => p.id === id).slots) {
      const el = document.getElementById(sid);
      for (const k in el) if (k.startsWith("on") && el[k] != null) out.push(sid + "." + k);
    }
    return out.sort();
  };
  Z.hooks = () => ({ live: (MK.liveHooks || []).length, jobs: MK.jobs && MK.jobs.subscribers ? MK.jobs.subscribers() : -1 });
  return true;
}"""

CYCLE_OPEN = r"""(id) => {
  const Z = window.__p0i;
  window.mokataIDE.show(id);                       // shown as a person shows it (its page-load mount updates)
  window.mokataIDE.unmount(id);
  const before = Z.hooks();                        // what the page holds with this component gone
  const z = ++Z.seq;
  Z.zone = z;
  try { window.mokataIDE.mount(id); MK.onModeFeatures(id); } finally { Z.zone = 0; }
  const streamed = [...Z.live.values()].filter((r) => r.z === z && r.kind === "listener"
    && r.what.endsWith(" on EventSource")).map((r) => r.what.split(" ")[0]).sort();
  return { z, before, streamed, handlersDuring: Z.handlers(id) };
}"""

CYCLE_CLOSE = r"""([id, z]) => {
  const Z = window.__p0i;
  window.mokataIDE.unmount(id);
  const out = { leaks: Z.report(z), made: Z.made[z] || 0, after: Z.hooks(), handlersAfter: Z.handlers(id) };
  window.mokataIDE.mount(id);                      // restore the page for the next panel
  return out;
}"""

PROBE = r"""() => {
  const Z = window.__p0i;
  const z = ++Z.seq;
  Z.zone = z;
  try {
    window.mokataIDE.register({ id: "p0i-leaky-probe", panels: [{ id: "p0i-probe", title: "Probe", tab: "review",
      mount(host) {
        window.addEventListener("resize", () => {});
        document.addEventListener("keyup", () => {}, { once: true });
        const t = setInterval(() => {}, 100000);
        new ResizeObserver(() => {}).observe(host);
        const off = new AbortController();
        window.addEventListener("blur", () => {}, { signal: off.signal });
        const b = document.createElement("button");
        host.append(b);
        b.addEventListener("click", () => {});              // dies with the host's content: never a leak
        off.abort();                                        // released by its signal: never a leak
        window.__p0iProbeTimer = t;
        return { dispose() {} };                            // releases NOTHING: the planted leak
      } }] });
  } finally { Z.zone = 0; }
  window.mokataIDE.unmount("p0i-probe");
  const leaks = Z.report(z).sort();
  clearInterval(window.__p0iProbeTimer);
  return leaks;
}"""


class EveryComponentDisposesWhatItMade(H.IdeFlow):
    FIXTURE = "shop"

    def setUp(self):
        super().setUp()
        self.until("document.readyState === 'complete' && !!(window.mokataIDE && window.MK && MK.jobs)",
                   "the page's feature scripts")
        self.assertTrue(self.page.evaluate(INSTRUMENT))
        # the open stream is what a mount attaches to: without it the stream listeners are never made, and a dispose
        # that forgot them would pass unseen (E-5)
        self.until("!!MK.liveState && MK.liveState() === 1", "the live stream open")

    def settle(self, what):
        """Two consecutive reads with nothing in flight, 200 ms apart: an event the test observes, no bare sleep."""
        quiet = 0
        deadline = time.time() + H.STEP_MS / 1000.0
        while time.time() < deadline:
            quiet = quiet + 1 if self.page.evaluate("window.__p0i.inflight === 0") else 0
            if quiet >= 2:
                return
            time.sleep(0.2)
        self.fail("%s: its reads never settled" % what)

    def test_1_every_registered_panel_unmounts_clean(self):
        ids = self.page.evaluate("window.mokataIDE.panels().filter((p) => p.mounted).map((p) => p.id)")
        self.assertGreaterEqual(len(ids), 4, "the registry holds the four shipped panels: %r" % ids)
        problems, made, streamed, handlers = {}, {}, {}, {}
        for pid in ids:
            opened = self.page.evaluate(CYCLE_OPEN, pid)
            streamed[pid] = opened["streamed"]
            self.settle(pid)
            got = self.page.evaluate(CYCLE_CLOSE, [pid, opened["z"]])
            made[pid] = got["made"]
            handlers[pid] = opened["handlersDuring"]
            bad = list(got["leaks"])
            # core markup carries no on-handler of its own, so a component's dispose must leave NONE on its slots
            # (a baseline taken after an earlier dispose would hide a handler that survived it)
            if got["handlersAfter"]:
                bad.append("on-handlers still set after dispose: %r (set while mounted: %r)" % (
                    got["handlersAfter"], opened["handlersDuring"]))
            if got["after"] != opened["before"]:
                bad.append("hooks %r -> %r" % (opened["before"], got["after"]))
            if bad:
                problems[pid] = bad
        self.assertEqual({}, problems, "live after dispose (made per panel: %r)" % made)
        self.assertGreater(made.get("activity", 0), 0,
                           "the Timeline's mount created nothing the counter saw: the count is blind (%r)" % made)
        self.assertIn("s1-clean.onclick", handlers.get("worktrees", []),
                      "the Worktrees mount set no on-handler the check saw: the handler check is blind (%r)" % handlers)
        self.assertEqual(["bus", "error", "job", "open"], streamed.get("activity"),
                         "the Timeline's mount did not attach to the open stream: its dispose of it goes unseen")

    def test_2_the_counter_sees_a_planted_leak_of_every_kind(self):
        leaks = self.page.evaluate(PROBE)
        self.assertEqual(["interval: interval", "listener: keyup on document", "listener: resize on window",
                          "observer: ResizeObserver"], [re.sub(r" \d+$", "", x) for x in leaks])
