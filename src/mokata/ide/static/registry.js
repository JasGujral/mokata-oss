// @ts-check
// mokata ide — the feature registry (0.0.26 P0, ID-API-CONTRACT): commands, panels, keybindings.
// Loaded FIRST (before app.js), as a classic script. Type-checked in CI (`tsc --checkJs`, scripts/tsc_check.py);
// its seams are typed in types/registry.d.ts. A feature is one file, static/features/<name>.js, that calls
//
//   window.mokataIDE.register({
//     id: "my-feature",
//     commands:    [{ id: "my.open", title: "My feature: open", run: () => ..., keys: "Mod+Shift+M" }],
//     keybindings: [{ keys: "Alt+3", command: "my.open", inFields: false }],
//     panels:      [{ id: "mine", title: "Mine", tab: "review", side: true, slots: ["core-el-id"],
//                     mount(host, ctx) { ...; return { update(state) {...}, dispose() {...} }; } }],
//   });
//
// The server writes a <script> tag for every static/features/*.js (sorted) after the core views
// and before boot.js — no edit to index.html or app.js. register() is ATOMIC: everything is
// checked first, and a conflict (a command id, a key combo, a panel id or a slot another owner holds,
// including the core's reserved keys below) throws, naming both owners — nothing is half-added; a
// panel whose mount() throws or returns no {dispose} is disposed and removed, and the feature is refused.
// The command list is what the command palette shows: commands() -> [{id, title, keys, feature}].
// SAFETY: like every view, a feature puts repo text in the DOM through textContent only.
"use strict";

(/** @param {Window & typeof globalThis} root */ function (root) {
  /** @type {MokataNamespace} */
  const MK = (root.MK = root.MK || {});

  // ---------------------------------------------------------------------------- key combos
  // Canonical form: [Mod+][Alt+][Shift+]Key. Ctrl and Cmd are ONE modifier ("Mod"): the page
  // already treats ⌘P and Ctrl+P alike, so a feature binding Ctrl+K owns ⌘K too. A letter is
  // upper-case; a single non-letter, non-digit character ("]", ">") carries no Shift (the
  // character already says it).
  /** @type {Record<string, "Mod" | "Alt" | "Shift">} */
  const MODS = { ctrl: "Mod", control: "Mod", cmd: "Mod", command: "Mod", meta: "Mod", mod: "Mod",
                 alt: "Alt", option: "Alt", opt: "Alt", shift: "Shift" };
  /** @type {Record<string, string>} */
  const NAMED = { esc: "Escape", escape: "Escape", enter: "Enter", return: "Enter", tab: "Tab",
                  space: "Space", " ": "Space", up: "ArrowUp", down: "ArrowDown", left: "ArrowLeft",
                  right: "ArrowRight", arrowup: "ArrowUp", arrowdown: "ArrowDown",
                  arrowleft: "ArrowLeft", arrowright: "ArrowRight", backspace: "Backspace",
                  delete: "Delete", home: "Home", end: "End", pageup: "PageUp", pagedown: "PageDown" };

  /** @param {string} k @returns {string | null} */
  function keyName(k) {
    if (k.length === 1) return /[a-z]/i.test(k) ? k.toUpperCase() : k;
    const low = k.toLowerCase();
    if (NAMED[low]) return NAMED[low];
    if (/^f([1-9]|1[0-2])$/.test(low)) return low.toUpperCase();
    return null;
  }

  /** @typedef {{Mod?: boolean, Alt?: boolean, Shift?: boolean}} Mods */
  /** @param {Mods} mods @param {string} key */
  function canonical(mods, key) {
    const printable = key.length === 1 && !/[A-Z0-9]/.test(key);
    const out = [];
    if (mods.Mod) out.push("Mod");
    if (mods.Alt) out.push("Alt");
    if (mods.Shift && !printable) out.push("Shift");
    out.push(key);
    return out.join("+");
  }

  /** @param {string} combo */
  function normalize(combo) {
    if (typeof combo !== "string" || !combo.trim()) throw new Error("a key combo is a string");
    const parts = combo.trim().split("+");
    const raw = parts.pop() || "+";              // "Mod++" binds the plus key
    /** @type {Mods} */
    const mods = {};
    for (const p of parts) {
      const m = MODS[p.trim().toLowerCase()];
      if (!m) throw new Error(`unknown modifier "${p}" in "${combo}"`);
      mods[m] = true;
    }
    const key = keyName(raw.trim() || raw);
    if (!key) throw new Error(`unknown key "${raw}" in "${combo}"`);
    return canonical(mods, key);
  }

  // The combos one keydown can mean: by ev.code (layout- and Alt-proof: macOS turns Alt+1 into
  // "¡") and by ev.key (what a symbol binding like ">" means).
  /** @param {KeyboardEvent} ev */
  function fromEvent(ev) {
    const mods = { Mod: !!(ev.ctrlKey || ev.metaKey), Alt: !!ev.altKey, Shift: !!ev.shiftKey };
    const out = [];
    const m = /^(?:Key([A-Z])|Digit([0-9]))$/.exec(ev.code || "");
    if (m) out.push(canonical(mods, m[1] || m[2]));
    const k = ev.key ? keyName(ev.key) : null;
    if (k) { const c = canonical(mods, k); if (!out.includes(c)) out.push(c); }
    return out;
  }

  // The keys the core views already handle with their own listeners (app.js onKey, the ⌘P
  // dialog, sessions.js, health.js). A feature may not bind them; to take one over, the stage
  // deletes the core handler AND its line here.
  /** @type {Record<string, string>} */
  const RESERVED = {
    "]": "app.js (next file)", "[": "app.js (previous file)", "J": "app.js (next change)",
    "K": "app.js (previous change)", "U": "app.js (next unseen)", "E": "app.js (open in Code)",
    "Alt+ArrowLeft": "app.js (back)", "Alt+ArrowRight": "app.js (forward)",
    "Escape": "app.js / health.js (close)", "Enter": "palette.js (pick)",
    "ArrowUp": "palette.js (move)", "ArrowDown": "palette.js (move)",
    ">": "sessions.js (next session)", "<": "sessions.js (previous session)",
    "!": "sessions.js (most urgent)",
    "G": "app.js (g r / g s / g c: go to a screen)", "?": "app.js (every key)",
  };

  // 0.0.26 P34 (R30, B-F16) — chords a BROWSER keeps for itself: Ctrl/⌘+W closes the IDE's window,
  // Ctrl/⌘+Tab switches browser tabs, Ctrl/⌘+Shift+T reopens a browser tab, and so on. A page
  // never sees them reliably, so the registry REFUSES them — bind an Alt chord instead.
  /** @type {Record<string, string>} */
  const BROWSER_RESERVED = {
    "Mod+W": "closes the browser tab", "Mod+Shift+W": "closes the browser window",
    "Mod+T": "opens a browser tab", "Mod+Shift+T": "reopens a closed browser tab",
    "Mod+N": "opens a browser window", "Mod+Shift+N": "opens a private window",
    "Mod+Tab": "switches browser tabs", "Mod+Shift+Tab": "switches browser tabs",
    "Mod+Q": "quits the browser", "Mod+L": "focuses the address bar",
  };

  /** @type {Map<string, {id: string, title: string, run: (...a: any[]) => unknown, when: (() => boolean) | null, feature: string}>} */
  const commands = new Map();
  /** @type {Map<string, {combo: string, command: string, inFields: boolean, feature: string}>} */
  const bindings = new Map();
  /** @typedef {{id: string, title: string, tab: string, side: boolean, full: boolean, feature: string,
   *             spec: MokataPanelSpec, host: HTMLElement | null, sideEl: HTMLElement | null,
   *             slots: Record<string, HTMLElement>, comp: MokataComponent | null}} PanelRec */
  /** @type {Map<string, PanelRec>} */
  const panels = new Map();
  /** @type {Set<string>} */
  const features = new Set();
  /** @type {string[]} */
  const conflicts = [];

  /** @param {string} combo */
  function owner(combo) {
    if (RESERVED[combo]) return "core " + RESERVED[combo];
    const b = bindings.get(combo);
    return b ? `${b.feature} (${b.command})` : null;
  }

  /** @param {string} msg @returns {never} */
  function fail(msg) {
    conflicts.push(msg);
    if (root.console) root.console.error("mokataIDE: " + msg);
    throw new Error(msg);
  }

  /** The slots every registered panel claims: slot id -> panel id. @returns {Map<string, string>} */
  function claimed() {
    const out = new Map();
    for (const p of panels.values()) for (const s of Object.keys(p.slots)) out.set(s, p.id);
    return out;
  }

  /** @param {MokataFeatureSpec} spec */
  function register(spec) {
    if (!spec || typeof spec.id !== "string" || !spec.id) fail("register({id, ...}) needs an id");
    const feature = spec.id;
    if (features.has(feature)) fail(`feature "${feature}" registered twice`);
    const cmds = spec.commands || [], keys = [...(spec.keybindings || [])], pans = spec.panels || [];
    // 1. check everything (nothing is added if anything conflicts)
    /** @type {Map<string, {id: string, title: string, run: (...a: any[]) => unknown, when: (() => boolean) | null, feature: string}>} */
    const newCmd = new Map();
    /** @type {Map<string, {combo: string, command: string, inFields: boolean, feature: string}>} */
    const newKey = new Map();
    /** @type {Map<string, MokataPanelSpec>} */
    const newPan = new Map();
    for (const c of cmds) {
      if (!c || typeof c.id !== "string" || typeof c.title !== "string" || typeof c.run !== "function")
        fail(`${feature}: a command needs {id, title, run}`);
      if (commands.has(c.id) || newCmd.has(c.id))
        fail(`command "${c.id}" is registered twice: by ${(commands.get(c.id) || { feature }).feature} and by ${feature}`);
      newCmd.set(c.id, { id: c.id, title: c.title, run: c.run, when: c.when || null, feature });
      if (c.keys) keys.push({ keys: c.keys, command: c.id, inFields: !!c.inFields });
    }
    for (const k of keys) {
      /** @type {string} */
      let combo = "";
      try { combo = normalize(k.keys); } catch (e) { fail(`${feature}: ${e instanceof Error ? e.message : e}`); }
      if (!commands.has(k.command) && !newCmd.has(k.command))
        fail(`${feature}: ${combo} binds unknown command "${k.command}"`);
      if (BROWSER_RESERVED[combo]) fail(`key ${combo} is the browser's (it ${BROWSER_RESERVED[combo]}) — ${feature} (${k.command}) must use an Alt chord`);
      const prior = owner(combo) || (newKey.has(combo) ? `${feature} (${(newKey.get(combo) || { command: "" }).command})` : null);
      if (prior) fail(`key ${combo} is taken: by ${prior}, wanted by ${feature} (${k.command})`);
      newKey.set(combo, { combo, command: k.command, inFields: !!k.inFields, feature });
    }
    const slotOwner = claimed();
    /** @type {Set<string>} */
    const regionIds = new Set();
    for (const v of MK.VIEWS || []) { regionIds.add("view-" + v.id); regionIds.add("panel-" + v.id); }
    for (const p of pans) { if (p && typeof p.id === "string") { regionIds.add("view-" + p.id); regionIds.add("panel-" + p.id); } }
    for (const p of pans) {
      if (!p || typeof p.id !== "string" || !/^[a-z][a-z0-9-]*$/.test(p.id) || typeof p.title !== "string")
        fail(`${feature}: a panel needs {id (lower-case), title}`);
      // 0.0.27 UX-SIMPLIFY: a panel is a VIEW of one of the three screens — never a screen of its own.
      if (!TABS.includes(p.tab)) fail(`${feature}: panel "${p.id}" needs tab: ${TABS.join(" | ")} — a feature adds a view to a screen, not a screen`);
      const legacy = /** @type {Record<string, unknown>} */ (/** @type {unknown} */ (p));
      if (legacy.chord !== undefined || legacy.icon !== undefined)
        fail(`${feature}: panel "${p.id}" has a chord or an icon — there is no rail; only the three screens have a g letter`);
      // 0.0.32 P0I (doc 115 §4.3): ONE component contract. `onShow` is gone — the component's update() is it.
      if (legacy.onShow !== undefined)
        fail(`${feature}: panel "${p.id}" has onShow — return {update, dispose} from mount(host, ctx) instead`);
      if (typeof p.mount !== "function")
        fail(`${feature}: panel "${p.id}" needs mount(host, ctx) returning {update?, dispose}`);
      const core = (MK.VIEWS || []).some((s) => s.id === p.id);
      if (core || panels.has(p.id) || newPan.has(p.id))
        fail(`panel "${p.id}" is taken: by ${core ? "core" : (panels.get(p.id) || { feature }).feature}, wanted by ${feature}`);
      const slots = p.slots === undefined ? [] : p.slots;
      if (!Array.isArray(slots) || slots.some((s) => typeof s !== "string" || !s))
        fail(`${feature}: panel "${p.id}" slots must be a list of element ids`);
      for (const s of slots) {
        // One owner per region: a slot is the core markup's element this component alone writes.
        if (slotOwner.has(s)) fail(`slot "${s}" is taken: by panel "${slotOwner.get(s)}", wanted by panel "${p.id}" (${feature})`);
        if (regionIds.has(s)) fail(`slot "${s}" is a panel's own section — ${feature} (panel "${p.id}") may not claim it`);
        if (root.document && !root.document.getElementById(s))
          fail(`${feature}: panel "${p.id}" claims slot "${s}", which the page does not hold`);
        slotOwner.set(s, p.id);
      }
      newPan.set(p.id, p);
    }
    // 2. mount every new panel; a failure disposes what was mounted and removes what was built — nothing is added
    /** @type {PanelRec[]} */
    const built = [];
    try {
      for (const p of newPan.values()) {
        const rec = build(p, feature);
        built.push(rec);
        attach(rec);
      }
    } catch (e) {
      for (const rec of built) {
        if (rec.comp) { try { rec.comp.dispose(); } catch (_e) { /* already failing: the first error is the one said */ } }
        if (rec.host) rec.host.remove();
        if (rec.sideEl) rec.sideEl.remove();
      }
      fail(e instanceof Error ? e.message : String(e));
    }
    // 3. apply
    features.add(feature);
    for (const [id, c] of newCmd) commands.set(id, c);
    for (const [combo, b] of newKey) bindings.set(combo, b);
    for (const rec of built) {
      panels.set(rec.id, rec);
      if (MK.VIEWS) MK.VIEWS.push({ id: rec.id, title: rec.title, tab: rec.tab, side: rec.side, full: rec.full,
                                    order: typeof rec.spec.order === "number" ? rec.spec.order : 50, feature });
    }
    return { commands: [...newCmd.keys()], keys: [...newKey.keys()], panels: [...newPan.keys()] };
  }

  // ---------------------------------------------------------------------------- views
  // 0.0.27 UX-SIMPLIFY: three screens (top tabs) — Review, Sessions, Code. A panel is a VIEW of one
  // of them: a sub-tab under the screen + a centre view (#view-<id>, the component's HOST), with `side: true` its
  // own side panel (#panel-<id>, ctx.side) in place of the screen's, with `full: true` neither side nor inspector.
  // `order` places the sub-tab. MK.setMode(id) is the one way to show it.
  // 0.0.32 P0I (doc 115 §4.3) — THE COMPONENT CONTRACT: mount(host, ctx) -> {update?(state), dispose()}.
  //   * mount builds DOM only (it runs at load — fetch nothing there) and writes only inside host, ctx.side and the
  //     slots it claimed (ctx.slots); every listener, timer, observer or hook it creates, dispose() releases.
  //   * update({shown: true}) runs each time the view is shown — state comes in here, never through window.MK.
  //   * mokataIDE.unmount(id) disposes it and empties host and side; mokataIDE.mount(id) mounts it again.
  // What the core hands components through ctx.core (doc 115 §5: never a new window.MK key). app.js calls
  // mokataIDE.provide({...}) as each service comes up; a component reads ctx.core.<name> when it needs it.
  // Tab-shown subscribers (doc 115 §5: a service on ctx.core, never a window.MK key): fn runs each time ANY view of `tab`
  // is shown (a tab click included). The returned function unsubscribes — a component calls it in dispose().
  /** @type {Set<{tab: string, fn: () => void}>} */
  const tabWatchers = new Set();
  /** @type {MokataCoreServices} */
  const core = {
    onTabShown(tab, fn) {
      const w = { tab, fn };
      tabWatchers.add(w);
      return () => { tabWatchers.delete(w); };
    },
  };
  const TABS = ["review", "sessions", "navigate"];
  /** @param {MokataPanelSpec} p @param {string} feature @returns {PanelRec} */
  function build(p, feature) {
    /** @type {PanelRec} */
    const rec = { id: p.id, title: p.title, tab: p.tab, side: !!p.side, full: !!p.full, feature, spec: p,
                  host: null, sideEl: null, slots: {}, comp: null };
    const doc = root.document;
    if (!doc) return rec;
    const left = doc.getElementById("left"), center = doc.querySelector("main.center");
    if (p.side) {
      const sec = doc.createElement("section");
      sec.className = "lp lp-pad"; sec.id = "panel-" + p.id; sec.hidden = true;
      sec.setAttribute("aria-label", p.title);
      if (left) left.append(sec);
      rec.sideEl = sec;
    }
    const view = doc.createElement("section");
    view.className = "view-pane"; view.id = "view-" + p.id; view.hidden = true;
    view.setAttribute("role", "tabpanel"); view.setAttribute("aria-label", p.title);
    if (center) center.append(view);
    rec.host = view;
    for (const s of p.slots || []) {
      const e = doc.getElementById(s);
      if (e) rec.slots[s] = e;
    }
    return rec;
  }

  /** Call the component's mount and hold what it returned; a wrong shape throws (and disposes it). @param {PanelRec} rec */
  function attach(rec) {
    if (!rec.host) return;                       // a DOM-less page: nothing to mount into
    const c = rec.spec.mount(rec.host, { side: rec.sideEl, slots: { ...rec.slots }, core,
                                         panel: { id: rec.id, title: rec.title, tab: rec.tab } });
    const shape = /** @type {Record<string, unknown> | null} */ (c && typeof c === "object" ? c : null);
    if (!shape || typeof shape.dispose !== "function" || (shape.update !== undefined && typeof shape.update !== "function")) {
      if (shape && typeof shape.dispose === "function") /** @type {MokataComponent} */ (c).dispose();
      throw new Error(`${rec.feature}: panel "${rec.id}" mount() must return {update?, dispose} — dispose is required`);
    }
    rec.comp = c;
  }

  /** @param {string} id @returns {PanelRec} */
  function known(id) {
    const rec = panels.get(id);
    if (!rec) throw new Error(`no panel "${id}"`);
    return rec;
  }

  /** @param {string} id */
  function mount(id) {
    const rec = known(id);
    if (rec.comp) throw new Error(`panel "${id}" is already mounted`);
    if (!rec.host) throw new Error(`panel "${id}" has no host on this page`);
    attach(rec);
  }

  /** @param {string} id */
  function unmount(id) {
    const rec = known(id);
    const c = rec.comp;
    if (!c) throw new Error(`panel "${id}" is not mounted`);
    rec.comp = null;
    try { c.dispose(); } finally {
      if (rec.host) rec.host.replaceChildren();
      if (rec.sideEl) rec.sideEl.replaceChildren();
    }
  }

  /** @param {string} id */
  function show(id) {
    if (panels.has(id) && MK.setMode) MK.setMode(id);      // update runs through MK.onModeFeatures
  }
  // boot.js calls every MK.onMode* on a view change: a feature view shown by restore, a sub-tab or a
  // command gets update({shown: true}) — when it is mounted.
  MK.onModeFeatures = (mode) => {
    const view = (MK.VIEWS || []).find((x) => x.id === mode);
    if (view && view.tab) for (const w of [...tabWatchers]) if (w.tab === view.tab) w.fn();
    const p = panels.get(mode);
    if (p && p.comp && p.comp.update) p.comp.update({ shown: true });
  };

  // ---------------------------------------------------------------------------- dispatch
  /** @param {KeyboardEvent} ev */
  function typing(ev) {
    const t = /** @type {HTMLElement | null} */ (ev.target);
    if (!t || t === root.document.body) return false;
    const tag = (t.tagName || "").toLowerCase();
    return tag === "input" || tag === "textarea" || tag === "select" || !!t.isContentEditable
      || !!(t.dataset && t.dataset.keys === "text");          // 0.0.31 S4: the terminal screen
  }

  /** @param {string} id @param {...unknown} args */
  function run(id, ...args) {
    const c = commands.get(id);
    if (!c) throw new Error(`no command "${id}"`);
    if (c.when && !c.when()) return false;
    c.run(...args);
    return true;
  }

  /** @param {KeyboardEvent} ev */
  function onKey(ev) {
    if (ev.defaultPrevented) return;              // a focused widget (the terminal) took it
    for (const combo of fromEvent(ev)) {
      const b = bindings.get(combo);
      if (!b) continue;
      if (!b.inFields && typing(ev)) return;
      // WCAG 2.1.4: a one-character binding (".") obeys the single-key switch (Keys dialog).
      if (/^[^+]$/.test(combo) && MK.singleKeysOn && !MK.singleKeysOn()) return;
      const c = commands.get(b.command);
      if (!c || (c.when && !c.when())) return;
      ev.preventDefault();
      c.run();
      return;
    }
  }
  if (root.document && root.document.addEventListener) root.document.addEventListener("keydown", onKey);

  /** @type {MokataRegistry} */
  const api = {
    register, run,
    commands: () => [...commands.values()].map((c) => ({
      id: c.id, title: c.title, feature: c.feature,
      keys: [...bindings.values()].filter((b) => b.command === c.id).map((b) => b.combo) }))
      .sort((a, b) => a.title.localeCompare(b.title)),
    bindings: () => [...bindings.values()].map((b) => ({ ...b })),
    reserved: () => ({ ...RESERVED }),
    panels: () => [...panels.values()].map((p) => ({ id: p.id, title: p.title, tab: p.tab, side: p.side, full: p.full,
                                                      slots: Object.keys(p.slots), feature: p.feature, mounted: !!p.comp })),
    browserReserved: () => ({ ...BROWSER_RESERVED }),
    features: () => [...features],
    conflicts: () => conflicts.slice(),
    keys: { normalize, fromEvent, owner },
    show, mount, unmount,
    provide(services) { Object.assign(core, services); },
  };
  root.mokataIDE = api;
  MK.ide = api;
})(/** @type {Window & typeof globalThis} */ (typeof window !== "undefined" ? window : globalThis));
