// @ts-check
// mokata ide — THE splitter (0.0.32 H5c, doc 114 IDE-14, doc 84 IDE-RESIZABLE-PANELS). Every split between panels is
// this one component, so none can be mouse-only or forget its size:
//   * a `separator` with aria-valuenow/min/max and a 1–3 word name;
//   * the keyboard: the arrow keys of its axis move it by STEP, Home/End go to the bounds, Enter resets it;
//   * the pointer: a drag (pointer capture), a double-click resets it;
//   * `onSize(px, keep)` runs on every change; `keep` is true when the size settles (a key, the end of a drag, a
//     reset) — the caller persists it then, per workspace, through the layout store.
// Component contract (doc 115 §4.3): mount(host, ctx) -> {update, dispose}; it writes only its host's attributes and
// releases every listener in dispose().

import { listen } from "./dom.js";

export const STEP = 24;

/**
 * @typedef {{
 *   axis: "x" | "y",
 *   label: string,
 *   size: () => number,
 *   min: () => number,
 *   max: () => number,
 *   initial: () => number,
 *   grow?: 1 | -1,
 *   onSize: (px: number, keep: boolean) => void,
 * }} SplitterOptions
 * `grow`: +1 when moving the handle right (x) or down (y) makes the panel bigger; -1 when it makes it smaller (a panel
 * at the right edge, a drawer at the bottom).
 */

/** Clamp `px` into [lo, hi] (hi never below lo). @param {number} px @param {number} lo @param {number} hi */
export function clamp(px, lo, hi) {
  return Math.round(Math.max(lo, Math.min(Math.max(lo, hi), px)));
}

/**
 * @param {HTMLElement} host the handle element
 * @param {SplitterOptions} opt
 * @returns {{update: (state: {shown?: boolean}) => void, dispose: () => void, set: (px: number, keep: boolean) => number}}
 */
export function mount(host, opt) {
  const grow = opt.grow || 1;
  const fwd = opt.axis === "x" ? "ArrowRight" : "ArrowDown";
  const back = opt.axis === "x" ? "ArrowLeft" : "ArrowUp";
  host.setAttribute("role", "separator");
  // aria-orientation names the separator's own line: a vertical bar resizes along x
  host.setAttribute("aria-orientation", opt.axis === "x" ? "vertical" : "horizontal");
  host.setAttribute("aria-label", opt.label);
  host.tabIndex = 0;

  /** @param {number} px @param {boolean} keep */
  function set(px, keep) {
    const v = clamp(px, opt.min(), opt.max());
    host.setAttribute("aria-valuemin", String(Math.round(opt.min())));
    host.setAttribute("aria-valuemax", String(Math.round(Math.max(opt.min(), opt.max()))));
    host.setAttribute("aria-valuenow", String(v));
    opt.onSize(v, keep);
    return v;
  }

  /** @param {Event} ev */
  function onKey(ev) {
    const k = /** @type {KeyboardEvent} */ (ev);
    const now = opt.size();
    /** @type {Record<string, number>} */
    const to = { [fwd]: now + STEP * grow, [back]: now - STEP * grow, Home: opt.min(), End: opt.max(), Enter: opt.initial() };
    if (!(k.key in to) || k.altKey || k.ctrlKey || k.metaKey) return;
    k.preventDefault();
    set(to[k.key], true);
  }

  /** @type {(() => void)[]} */
  let dragOff = [];
  function endDrag() { for (const off of dragOff) off(); dragOff = []; }
  /** @param {Event} ev */
  function onDown(ev) {
    const p = /** @type {PointerEvent} */ (ev);
    if (p.button !== 0) return;
    p.preventDefault();
    const at0 = opt.axis === "x" ? p.clientX : p.clientY, s0 = opt.size();
    /** @param {Event} e */
    const at = (e) => { const q = /** @type {PointerEvent} */ (e); return s0 + ((opt.axis === "x" ? q.clientX : q.clientY) - at0) * grow; };
    try { host.setPointerCapture(p.pointerId); } catch (_e) { /* a synthetic event: the window listeners still work */ }
    endDrag();
    dragOff = [
      listen(window, "pointermove", (e) => { set(at(e), false); }),
      listen(window, "pointerup", (e) => { endDrag(); set(at(e), true); }),
      listen(window, "pointercancel", () => { endDrag(); set(opt.size(), true); }),
    ];
  }

  const offs = [
    listen(host, "keydown", onKey),
    listen(host, "pointerdown", onDown),
    listen(host, "dblclick", () => { set(opt.initial(), true); }),
  ];
  set(opt.size(), false);
  return {
    set,
    update() { set(opt.size(), false); },
    dispose() { endDrag(); for (const off of offs) off(); },
  };
}
