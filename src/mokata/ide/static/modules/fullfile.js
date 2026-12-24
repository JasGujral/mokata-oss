// @ts-check
// mokata ide — the Full file view of a change (0.0.32 H5c; doc 114 IDE-15, IDE-16; doc 84 IDE-FULL-FILE-VIEW,
// IDE-FULL-FILE-INLINE-DIFF). A view of the Review screen: the file Review shows, as the WHOLE file with every added,
// removed and changed line marked in place, and Next/Previous change. "Both" reads the change; "Old" is the whole old
// file, "New" the whole new file.
//
// The unchanged lines between hunks come from the same door the Diff view's "expand context" uses
// (`/api/diff/context`, paged, read at the change's own `rev`/`snap`/`session`), so the full file is the file the
// change was made to, never a guess. Writes nothing. Repo text reaches the DOM through textContent only.
// Component contract (doc 115 §4.3): mount(host, ctx) -> {update, dispose}; it writes only inside its host.

import { api, el, listen } from "./dom.js";

const PAGE = 500;            // = ide/diffview.py PAGE_MAX: one context page

/** @typedef {{kind: " " | "-" | "+", old: number | null, nu: number | null, text: string}} Row */

/**
 * The full file's rows, from the change's hunks and the unchanged runs between them. Pure.
 * `context(from, count)` answers the NEW side's lines [from, from + count) (fewer at the end of the file).
 * @param {MokataDiffFile} f
 * @param {(from: number, count: number) => Promise<{lines: string[], eof: boolean}>} context
 * @returns {Promise<Row[]>}
 */
export async function rowsOf(f, context) {
  /** @type {Row[]} */
  const rows = [];
  let nextNew = 1, delta = 0;           // delta: an unchanged line's old number minus its new number
  /** @param {number} from @param {number | null} to  null = to the end of the file */
  async function gap(from, to) {
    let at = from;
    while (to === null || at <= to) {
      const want = to === null ? PAGE : Math.min(PAGE, to - at + 1);
      if (want <= 0) break;
      const got = await context(at, want);
      for (const text of got.lines) { rows.push({ kind: " ", old: at + delta, nu: at, text }); at++; }
      if (got.eof || got.lines.length < want || !got.lines.length) break;
    }
  }
  for (const h of f.hunks || []) {
    const m = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))?/.exec(h.header || "");
    if (!m) continue;
    const oC = m[2] === undefined ? 1 : parseInt(m[2], 10), nC = m[4] === undefined ? 1 : parseInt(m[4], 10);
    // a side with count 0 names the line BEFORE the hunk (git's convention): its first line is start + 1
    const oS = parseInt(m[1], 10) + (oC === 0 ? 1 : 0), nS = parseInt(m[3], 10) + (nC === 0 ? 1 : 0);
    delta = oS - nS;
    if (nS > nextNew) await gap(nextNew, nS - 1);
    for (const [kind, o, n, text] of h.lines) rows.push({ kind: kind === "-" ? "-" : kind === "+" ? "+" : " ", old: o, nu: n, text });
    nextNew = nS + nC;
    delta = (oS + oC) - (nS + nC);
  }
  if (f.status !== "deleted") await gap(nextNew, null);
  return rows;
}

/** The index of each change block's first row (a run of +/- rows). @param {Row[]} rows */
export function changeStarts(rows) {
  const out = [];
  for (let i = 0; i < rows.length; i++) if (rows[i].kind !== " " && (i === 0 || rows[i - 1].kind === " ")) out.push(i);
  return out;
}

/** @param {HTMLElement} host @param {MokataMountContext} ctx */
export function mount(host, ctx) {
  /** @type {(() => void)[]} */
  const offs = [];
  const bar = el("div", "bar ff-bar");
  const title = el("h2", "ff-title", "Full file");
  const show = el("div", "tabs-inline ff-show");
  show.setAttribute("role", "radiogroup");
  show.setAttribute("aria-label", "Show");
  /** @type {Record<string, HTMLButtonElement>} */
  const pick = {};
  for (const [k, label] of [["both", "Both"], ["old", "Old"], ["new", "New"]]) {
    const b = el("button", "btn small ff-pick", label);
    b.type = "button";
    b.setAttribute("role", "radio");
    b.dataset.show = k;
    pick[k] = b;
    show.append(b);
  }
  const prev = el("button", "btn ff-prev", "Previous change");
  const next = el("button", "btn ff-next", "Next change");
  prev.type = next.type = "button";
  const where = el("span", "small dim ff-where");
  where.setAttribute("role", "status");
  bar.append(title, show, prev, next, where);
  const scroll = el("div", "scroll ff-scroll");
  const body = el("div", "ff-body mono");
  body.setAttribute("aria-label", "Full file");
  scroll.append(body);
  host.append(bar, scroll);

  let mode = "both";
  /** @type {Row[]} */
  let rows = [];
  /** @type {HTMLElement[]} */
  let blocks = [];
  let at = -1, shownFor = /** @type {MokataDiffFile | null} */ (null), seq = 0, visible = false;

  function paintPick() {
    for (const [k, b] of Object.entries(pick)) {
      b.setAttribute("aria-checked", String(k === mode));
      b.classList.toggle("active", k === mode);
    }
    body.dataset.show = mode;
  }
  function paint() {
    const frag = document.createDocumentFragment();
    blocks = [];
    const starts = new Set(changeStarts(rows));
    rows.forEach((r, i) => {
      const line = el("div", "ff-line" + (r.kind === "+" ? " ff-add" : r.kind === "-" ? " ff-del" : ""));
      line.append(el("span", "ff-no ff-old", r.old === null ? "" : String(r.old)),
                  el("span", "ff-no ff-new", r.nu === null ? "" : String(r.nu)),
                  el("span", "ff-sign", r.kind === " " ? "" : r.kind),
                  el("span", "ff-text", r.text));
      if (starts.has(i)) { line.classList.add("ff-change"); line.tabIndex = -1; blocks.push(line); }
      frag.append(line);
    });
    body.replaceChildren(frag);
    at = -1;
    say();
  }
  function say() {
    where.textContent = blocks.length ? (at < 0 ? `${blocks.length} changes` : `Change ${at + 1} of ${blocks.length}`) : "No change";
    prev.disabled = !blocks.length;
    next.disabled = !blocks.length;
  }
  /** @param {number} d */
  function go(d) {
    if (!blocks.length) return;
    at = at < 0 ? (d > 0 ? 0 : blocks.length - 1) : (at + d + blocks.length) % blocks.length;
    const b = blocks[at];
    b.scrollIntoView({ block: "center" });
    b.focus({ preventScroll: true });
    say();
  }
  async function load() {
    const f = ctx.core.reviewFile ? ctx.core.reviewFile() : null;
    if (f === shownFor && rows.length) return;
    shownFor = f;
    const mine = ++seq;
    rows = []; blocks = [];
    if (!f) { title.textContent = "Full file"; body.replaceChildren(el("p", "empty", "No changed file selected.")); say(); return; }
    title.textContent = f.path;
    if (f.binary || !(f.hunks || []).length) { body.replaceChildren(el("p", "empty", "No text change to show in full.")); say(); return; }
    body.replaceChildren(el("p", "dim small", "Reading the whole file…"));
    /** @type {string | null} */
    let failed = null;
    const got = await rowsOf(f, async (from, count) => {
      const q = new URLSearchParams({ path: f.path, start: String(from), count: String(count) });
      for (const k of ["rev", "snap", "session"]) if (f.ctx && f.ctx[k]) q.set(k, f.ctx[k]);
      const d = await api("/api/diff/context?" + q.toString());
      if (!d || d.error || d.state !== "ok") { failed = (d && (d.note || d.error)) || "could not read the file"; return { lines: [], eof: true }; }
      return { lines: d.lines || [], eof: !!d.eof };
    });
    if (mine !== seq) return;
    rows = got;
    paint();
    if (failed) body.prepend(el("p", "warn small ff-partial", `Showing the changed lines only: ${failed}`));
  }

  for (const b of Object.values(pick)) offs.push(listen(b, "click", () => { mode = b.dataset.show || "both"; paintPick(); }));
  offs.push(listen(prev, "click", () => go(-1)), listen(next, "click", () => go(1)));
  if (ctx.core.onReviewFile) offs.push(ctx.core.onReviewFile(() => { if (visible) load(); }));
  if (ctx.core.onTabShown) offs.push(ctx.core.onTabShown("review", () => { visible = !host.hidden; }));
  paintPick();
  say();
  return {
    /** @param {{shown?: boolean}} s */
    update(s) { if (s && s.shown) { visible = true; load(); } },
    dispose() { seq++; for (const off of offs) off(); },
  };
}

window.mokataIDE.register({
  id: "fullfile",
  panels: [{ id: "fullfile", title: "Full file", tab: "review", order: 15, mount }],
});
