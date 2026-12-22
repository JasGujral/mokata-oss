// @ts-check
// mokata ide — the workspace (0.0.32 H5c; doc 114 IDE-14; doc 84 IDE-RESIZABLE-PANELS, IDE-SPLIT-WORKSPACE). The layout
// owner: it puts one splitter (./splitter.js) on every split between panels and holds the two groups — the FILE group
// (the screens) and the CLAUDE group (the terminal running `claude`):
//
//   files     the Claude group closed (the terminal drawer hidden)
//   stacked   the Claude group under the files (the drawer; its height is a splitter)
//   side      the Claude group beside the files, full height (its width is a splitter); below 761 px it stacks
//   claude    the Claude group alone
//
// Sizes and the layout are remembered PER WORKSPACE on the server (`/api/layout`, ide/layout.py), never per browser.
// A layout change is CSS only: the terminal element is never re-created, so its scroll, history and the running
// program survive (doc 84 IDE-SPLIT-WORKSPACE-DESIGN (e)). Two commands, through the registry: Alt+L the next layout,
// Alt+O focus to the other group. Writes nothing to window.MK (doc 115 §5).

import { api, el, listen } from "./dom.js";
import * as splitter from "./splitter.js";

const LAYOUTS = /** @type {const} */ (["files", "side", "stacked", "claude"]);
/** @typedef {typeof LAYOUTS[number]} Layout */
const SAVE_MS = 400;

/** @param {string} id @returns {HTMLElement | null} */
const byId = (id) => document.getElementById(id);

/**
 * The workspace component. `host` is the page body (the layout owner writes only body data/CSS variables, the
 * handles it creates, and the drawer's height — as the deleted MK.splitter did).
 * @param {HTMLElement} host
 * @returns {{update: (s: {shown?: boolean}) => void, dispose: () => void, layout: () => Layout, setLayout: (l: Layout, keep: boolean) => void, swap: () => void, next: () => void}}
 */
export function mount(host) {
  /** @param {string} id @returns {HTMLElement} */
  const need = (id) => { const e = byId(id); if (!e) throw new Error(`workspace: the page has no #${id}`); return e; };
  const shell = need("shell"), drawer = need("term-drawer"), left = need("left"), insp = need("inspector");
  /** @type {(() => void)[]} */
  const offs = [];
  /** @type {Record<string, number>} */
  let pending = {};
  let timer = 0;
  /** @type {Layout} */
  let orient = "stacked";
  /** @type {HTMLElement | null} */
  let lastFile = null;

  function save() {
    const sizes = pending;
    pending = {};
    timer = 0;
    if (Object.keys(sizes).length) api("/api/layout", { sizes }).catch(() => {});
  }
  /** @param {string} key @param {number} px */
  function keep(key, px) {
    pending[key] = px;
    if (!timer) timer = window.setTimeout(save, SAVE_MS);
  }
  function settled() { window.dispatchEvent(new Event("resize")); }      // the terminal re-measures on resize

  const W = () => window.innerWidth, H = () => window.innerHeight;

  /** @param {string} id @param {string} cls @param {HTMLElement} into */
  function handle(id, cls, into) {
    const h = byId(id) || el("div", "ws-split " + cls);
    h.id = id;
    if (!h.parentElement) into.append(h);
    return h;
  }
  const comps = [
    splitter.mount(handle("ws-split-left", "ws-split-x ws-split-left", shell), {
      axis: "x", label: "Resize side panel", grow: 1,
      size: () => left.getBoundingClientRect().width || 300, min: () => 160, max: () => Math.round(W() * 0.45),
      initial: () => 300,
      onSize: (px, k) => { host.style.setProperty("--ws-left", px + "px"); if (k) { keep("left", px); settled(); } },
    }),
    splitter.mount(handle("ws-split-insp", "ws-split-x ws-split-insp", shell), {
      axis: "x", label: "Resize inspector", grow: -1,
      size: () => insp.getBoundingClientRect().width || 320, min: () => 200, max: () => Math.round(W() * 0.45),
      initial: () => 320,
      onSize: (px, k) => { host.style.setProperty("--ws-insp", px + "px"); if (k) { keep("insp", px); settled(); } },
    }),
    splitter.mount(handle("ws-split-claude", "ws-split-x ws-split-claude", drawer), {
      axis: "x", label: "Resize Claude", grow: -1,
      size: () => (orient === "side" ? drawer.getBoundingClientRect().width : 0) || Math.round(W() * 0.4),
      min: () => 280, max: () => Math.round(W() * 0.7), initial: () => Math.round(W() * 0.4),
      onSize: (px, k) => { host.style.setProperty("--ws-claude", px + "px"); if (k) { keep("claude", px); settled(); } },
    }),
  ];
  const termHandle = byId("term-split");
  if (termHandle) {
    comps.push(splitter.mount(termHandle, {
      axis: "y", label: "Resize terminal", grow: -1,
      size: () => drawer.getBoundingClientRect().height || 300, min: () => 120, max: () => Math.round(H() * 0.8),
      initial: () => Math.round(H() * 0.38),
      onSize: (px, k) => { drawer.style.height = px + "px"; if (k) { keep("term", px); settled(); } },
    }));
  }
  const [cLeft, cInsp, cClaude, cTerm] = comps;

  /** The top of the file group: where a side Claude group starts (below the top bar and any banner). */
  function measure() {
    host.style.setProperty("--ws-top", Math.round(shell.getBoundingClientRect().top) + "px");
    host.dataset.wsClaude = drawer.hidden ? "0" : "1";
  }
  /** @returns {Layout} */
  function layout() { return drawer.hidden ? "files" : orient; }
  /** @param {Layout} l @param {boolean} persist */
  function setLayout(l, persist) {
    if (l !== "files") {
      orient = l;
      host.dataset.wsLayout = l;
      if (drawer.hidden) {
        const t = byId("term-toggle");
        if (t && !t.hidden) t.click(); else drawer.hidden = false;      // the toggle asks the terminal for its state
      }
    } else if (!drawer.hidden) {
      const t = byId("term-toggle");
      if (t && !t.hidden) t.click(); else drawer.hidden = true;
    }
    measure();
    settled();
    if (persist) api("/api/layout", { layout: l }).catch(() => {});
  }
  function next() {
    const i = LAYOUTS.indexOf(layout());
    setLayout(LAYOUTS[(i + 1) % LAYOUTS.length], true);
  }
  /** Focus moves to the other group; the Claude group opens if it is closed. */
  function swap() {
    const a = document.activeElement;
    if (a && drawer.contains(a)) {
      const back = lastFile && document.contains(lastFile) ? lastFile : byId("diff") || shell;
      if (back && !back.hasAttribute("tabindex") && !/^(A|BUTTON|INPUT|SELECT|TEXTAREA)$/.test(back.tagName)) back.tabIndex = -1;
      if (back) back.focus();
      return;
    }
    if (drawer.hidden) setLayout(orient === "claude" ? "claude" : orient, false);
    const screen = byId("term-screen");
    const target = screen && screen.offsetParent !== null ? screen : drawer.querySelector("button:not([disabled]):not([hidden])");
    if (target instanceof HTMLElement) target.focus();
  }

  offs.push(listen(document, "focusin", (ev) => {
    const t = ev.target;
    if (t instanceof HTMLElement && shell.contains(t)) lastFile = t;
  }));
  let rt = 0;
  offs.push(listen(window, "resize", () => {
    window.clearTimeout(rt);
    rt = window.setTimeout(() => { measure(); for (const c of comps) c.update({}); }, 150);
  }));
  const watch = new MutationObserver(() => { measure(); });
  watch.observe(drawer, { attributes: true, attributeFilter: ["hidden"] });
  offs.push(() => watch.disconnect());

  host.dataset.wsLayout = orient;
  measure();
  // the saved layout, per workspace: sizes and the orientation (never opens the terminal by itself)
  api("/api/layout").then((d) => {
    if (!d || d.error) return;
    const s = d.sizes || {};
    if (typeof s.left === "number") cLeft.set(s.left, false);
    if (typeof s.insp === "number") cInsp.set(s.insp, false);
    if (typeof s.claude === "number") cClaude.set(s.claude, false);
    if (cTerm && typeof s.term === "number") cTerm.set(s.term, false);
    if (d.layout && d.layout !== "files" && LAYOUTS.includes(d.layout)) { orient = d.layout; host.dataset.wsLayout = orient; }
    host.dataset.wsReady = "1";
    measure();
  }).catch(() => { host.dataset.wsReady = "1"; });

  return {
    layout, setLayout, swap,
    update() { measure(); },
    dispose() {
      if (timer) { window.clearTimeout(timer); save(); }
      window.clearTimeout(rt);
      for (const c of comps) c.dispose();
      for (const off of offs) off();
      for (const id of ["ws-split-left", "ws-split-insp", "ws-split-claude"]) { const h = byId(id); if (h) h.remove(); }
    },
    next,
  };
}

const ws = mount(document.body);
window.mokataIDE.register({
  id: "workspace",
  commands: [
    { id: "workspace.layout", title: "Layout: next", keys: "Alt+L", inFields: true, run: () => ws.next() },
    { id: "workspace.swap", title: "Focus: other group", keys: "Alt+O", inFields: true, run: () => ws.swap() },
    { id: "workspace.side", title: "Layout: Claude beside", run: () => ws.setLayout("side", true) },
    { id: "workspace.stacked", title: "Layout: Claude below", run: () => ws.setLayout("stacked", true) },
  ],
});
