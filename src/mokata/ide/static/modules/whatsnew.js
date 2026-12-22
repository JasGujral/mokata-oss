// @ts-check
// mokata ide — "what's new", once after an upgrade (0.0.32 H5c; doc 114 REL-6). The server answers the Releases-page
// entry of the RUNNING mokata (`/api/whats-new`) only while it has not been dismissed in this workspace; the window
// shows one quiet line under the top bar (never a dialog: nothing takes focus or blocks the window), "Read" opens the
// entry as plain text (`plain`: never HTML, never the renderer), "Dismiss" records it and removes the line.
// Writes nothing to window.MK. Repo text never reaches here; the entry is mokata's own shipped page.

import { api, el, listen } from "./dom.js";

/**
 * The entry as TEXT: paragraphs and bullet lists, the inline marks (`**`, backticks, link targets) dropped. Never
 * HTML and never the Markdown renderer — the one door (features/render.js) keeps its callers to surfaces with a
 * hostile run, and this text needs none of what it draws.
 * @param {string} md @returns {HTMLElement[]}
 */
export function plain(md) {
  const text = (/** @type {string} */ s) => s.replace(/\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/\*\*|__|`/g, "").trim();
  /** @type {HTMLElement[]} */
  const out = [];
  for (const block of md.split(/\n\s*\n/)) {
    const lines = block.split("\n").filter((l) => l.trim());
    if (!lines.length) continue;
    if (lines.every((l) => /^\s*[-*] /.test(l))) {
      const ul = el("ul", "small");
      for (const l of lines) ul.append(el("li", "", text(l.replace(/^\s*[-*] /, ""))));
      out.push(ul);
    } else out.push(el("p", "small", text(lines.join(" ").replace(/^#+\s*/, ""))));
  }
  return out;
}

/** @param {HTMLElement} host the element the line is inserted after (the top bar) */
export function mount(host) {
  /** @type {(() => void)[]} */
  const offs = [];
  /** @type {HTMLElement | null} */
  let line = null;
  let gone = false;

  /** @param {{version: string, date: string, markdown: string}} entry */
  function show(entry) {
    const box = el("section", "ws-new");
    box.id = "ws-whatsnew";
    box.setAttribute("aria-label", "What's new");
    const read = el("button", "btn small", "Read");
    const dismiss = el("button", "btn small", "Dismiss");
    read.type = dismiss.type = "button";
    read.setAttribute("aria-expanded", "false");
    const body = el("div", "ws-new-body");
    body.hidden = true;
    box.append(el("b", "", `What's new in ${entry.version}`), el("span", "small dim", entry.date), read, dismiss, body);
    offs.push(listen(read, "click", () => {
      const open = body.hidden;
      body.hidden = !open;
      read.setAttribute("aria-expanded", String(open));
      if (open && !body.childNodes.length) body.append(...plain(entry.markdown));
    }));
    offs.push(listen(dismiss, "click", () => {
      api("/api/whats-new", { seen: true }).catch(() => {});
      box.remove();
      line = null;
      window.dispatchEvent(new Event("resize"));      // the side Claude group re-measures where the files start
    }));
    host.after(box);
    line = box;
    window.dispatchEvent(new Event("resize"));
  }

  api("/api/whats-new").then((d) => {
    if (!gone && d && d.state === "show" && d.entry) show(d.entry);
  }).catch(() => {});
  return {
    update() {},
    dispose() { gone = true; for (const off of offs) off(); if (line) line.remove(); },
  };
}

const top = document.querySelector("header.top");
if (top instanceof HTMLElement) mount(top);
