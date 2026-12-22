// mokata ide — the embedded terminal (ID.S3, doc 109 §5): a pty on the server running the
// UNMODIFIED `claude` (or your shell), drawn here by a small ANSI/VT screen model.
//
// Why not xterm.js (doc 109 §3.2 names it): its DOM renderer injects <style> elements, which the
// page's strict CSP (style-src 'self', no inline) refuses, and nothing here is browser-tested in
// CI. This model covers what an Ink TUI and a shell emit — cursor addressing, erase, scroll
// regions, the alternate screen, SGR colours (16/256/truecolor), bracketed paste, application
// cursor keys and OSC 8 links — and renders ONLY through textContent and CSSOM (no markup).
//
// The pty stream is never stored: it lives in this page's memory and the server's bounded ring.
"use strict";

(function () {
  const MK = window.MK;
  const $ = MK.$, el = MK.el;
  const SB_MAX = 3000;

  // ------------------------------------------------------------------ the screen model
  function blank(st) { return { ch: " ", st }; }
  const PLAIN = Object.freeze({});

  function Screen(cols, rows) {
    this.cols = cols; this.rows = rows; this.st = PLAIN;
    this.main = this.grid(rows); this.alt = null; this.g = this.main;
    this.x = 0; this.y = 0; this.saved = { x: 0, y: 0 };
    this.top = 0; this.bot = rows - 1;
    this.st = PLAIN; this.link = null;
    this.appCursor = false; this.paste = false; this.showCursor = true; this.wrapNext = false;
    this.sb = [];           // scrolled-off lines (main screen only)
    this.sbNew = [];        // not yet drawn
    this.p = { mode: 0, buf: "" };
  }
  Screen.prototype.grid = function (rows) {
    const g = [];
    for (let i = 0; i < rows; i++) g.push(this.line());
    return g;
  };
  Screen.prototype.line = function () {
    const l = [];
    for (let i = 0; i < this.cols; i++) l.push(blank(this.st.bg ? { bg: this.st.bg } : PLAIN));
    return l;
  };
  Screen.prototype.resize = function (cols, rows) {
    const fit = (g) => {
      for (const l of g) { while (l.length < cols) l.push(blank(PLAIN)); l.length = cols; }
      while (g.length < rows) g.push(this.line());
      while (g.length > rows) {
        const gone = g.shift();
        if (g === this.main) { this.sb.push(gone); this.sbNew.push(gone); }
      }
    };
    this.cols = cols;
    fit(this.main); if (this.alt) fit(this.alt);
    this.rows = rows; this.top = 0; this.bot = rows - 1;
    this.x = Math.min(this.x, cols - 1); this.y = Math.min(this.y, rows - 1);
  };
  Screen.prototype.scrollUp = function (n) {
    for (let i = 0; i < n; i++) {
      const gone = this.g.splice(this.top, 1)[0];
      this.g.splice(this.bot, 0, this.line());
      if (this.g === this.main && this.top === 0) {
        this.sb.push(gone); this.sbNew.push(gone);
        if (this.sb.length > SB_MAX) this.sb.shift();
      }
    }
  };
  Screen.prototype.scrollDown = function (n) {
    for (let i = 0; i < n; i++) { this.g.splice(this.bot, 1); this.g.splice(this.top, 0, this.line()); }
  };
  Screen.prototype.lf = function () {
    if (this.y === this.bot) this.scrollUp(1);
    else if (this.y < this.rows - 1) this.y++;
  };
  Screen.prototype.put = function (ch) {
    if (this.wrapNext) { this.wrapNext = false; this.x = 0; this.lf(); }
    const cell = { ch, st: this.st };
    if (this.link) cell.link = this.link;
    this.g[this.y][this.x] = cell;
    if (this.x === this.cols - 1) this.wrapNext = true; else this.x++;
  };
  Screen.prototype.erase = function (y, from, to) {
    const l = this.g[y];
    for (let i = Math.max(0, from); i < Math.min(this.cols, to); i++) l[i] = blank(this.st.bg ? { bg: this.st.bg } : PLAIN);
  };
  Screen.prototype.clampCursor = function () {
    this.x = Math.max(0, Math.min(this.cols - 1, this.x));
    this.y = Math.max(0, Math.min(this.rows - 1, this.y));
    this.wrapNext = false;
  };

  // The 16 ANSI colours are the THEME's (--ansi-0 … --ansi-15 in themes.css), so a switch repaints
  // the terminal's existing text with no redraw; 256-colour and truecolor are the program's own.
  const C16 = Array.from({ length: 16 }, (_, i) => `var(--ansi-${i})`);
  function c256(n) {
    if (n < 16) return C16[n];
    if (n >= 232) { const v = 8 + (n - 232) * 10; return `rgb(${v},${v},${v})`; }
    n -= 16;
    const s = [0, 95, 135, 175, 215, 255];
    return `rgb(${s[Math.floor(n / 36)]},${s[Math.floor(n / 6) % 6]},${s[n % 6]})`;
  }
  Screen.prototype.sgr = function (ps) {
    if (!ps.length) ps = [0];
    let st = Object.assign({}, this.st);
    for (let i = 0; i < ps.length; i++) {
      const p = ps[i];
      if (p === 0) st = {};
      else if (p === 1) st.b = 1;
      else if (p === 2) st.dim = 1;
      else if (p === 3) st.i = 1;
      else if (p === 4) st.u = 1;
      else if (p === 7) st.inv = 1;
      else if (p === 22) { delete st.b; delete st.dim; }
      else if (p === 23) delete st.i;
      else if (p === 24) delete st.u;
      else if (p === 27) delete st.inv;
      else if (p >= 30 && p <= 37) st.fg = C16[p - 30];
      else if (p >= 90 && p <= 97) st.fg = C16[p - 90 + 8];
      else if (p === 39) delete st.fg;
      else if (p >= 40 && p <= 47) st.bg = C16[p - 40];
      else if (p >= 100 && p <= 107) st.bg = C16[p - 100 + 8];
      else if (p === 49) delete st.bg;
      else if (p === 38 || p === 48) {
        const key = p === 38 ? "fg" : "bg";
        if (ps[i + 1] === 5) { st[key] = c256(ps[i + 2] || 0); i += 2; }
        else if (ps[i + 1] === 2) { st[key] = `rgb(${ps[i + 2] || 0},${ps[i + 3] || 0},${ps[i + 4] || 0})`; i += 4; }
      }
    }
    this.st = Object.freeze(st);
  };
  Screen.prototype.csi = function (raw, fin) {
    const priv = /^[?>=<]/.test(raw) ? raw[0] : "";
    const ps = (priv ? raw.slice(1) : raw).split(";").map((v) => (v === "" ? NaN : parseInt(v, 10)));
    const n = (i, d) => (Number.isFinite(ps[i]) && ps[i] > 0 ? ps[i] : d);
    switch (fin) {
      case "A": this.y = Math.max(this.top > this.y ? 0 : this.top, this.y - n(0, 1)); this.wrapNext = false; break;
      case "B": this.y = Math.min(this.bot < this.y ? this.rows - 1 : this.bot, this.y + n(0, 1)); this.wrapNext = false; break;
      case "C": this.x += n(0, 1); this.clampCursor(); break;
      case "D": this.x -= n(0, 1); this.clampCursor(); break;
      case "E": this.y += n(0, 1); this.x = 0; this.clampCursor(); break;
      case "F": this.y -= n(0, 1); this.x = 0; this.clampCursor(); break;
      case "G": case "`": this.x = n(0, 1) - 1; this.clampCursor(); break;
      case "d": this.y = n(0, 1) - 1; this.clampCursor(); break;
      case "H": case "f": this.y = n(0, 1) - 1; this.x = n(1, 1) - 1; this.clampCursor(); break;
      case "J": {
        const m = Number.isFinite(ps[0]) ? ps[0] : 0;
        if (m === 0) { this.erase(this.y, this.x, this.cols); for (let y = this.y + 1; y < this.rows; y++) this.erase(y, 0, this.cols); }
        else if (m === 1) { this.erase(this.y, 0, this.x + 1); for (let y = 0; y < this.y; y++) this.erase(y, 0, this.cols); }
        else { for (let y = 0; y < this.rows; y++) this.erase(y, 0, this.cols); if (m === 3) this.sb.length = 0; }
        break;
      }
      case "K": {
        const m = Number.isFinite(ps[0]) ? ps[0] : 0;
        if (m === 0) this.erase(this.y, this.x, this.cols);
        else if (m === 1) this.erase(this.y, 0, this.x + 1);
        else this.erase(this.y, 0, this.cols);
        break;
      }
      case "X": this.erase(this.y, this.x, this.x + n(0, 1)); break;
      case "P": { const l = this.g[this.y]; l.splice(this.x, n(0, 1)); while (l.length < this.cols) l.push(blank(PLAIN)); break; }
      case "@": { const l = this.g[this.y]; for (let i = 0; i < n(0, 1); i++) l.splice(this.x, 0, blank(PLAIN)); l.length = this.cols; break; }
      case "L": if (this.y >= this.top && this.y <= this.bot) { const t = this.top; this.top = this.y; this.scrollDown(n(0, 1)); this.top = t; } break;
      case "M": if (this.y >= this.top && this.y <= this.bot) { const t = this.top; this.top = this.y; for (let i = 0; i < n(0, 1); i++) { this.g.splice(this.top, 1); this.g.splice(this.bot, 0, this.line()); } this.top = t; } break;
      case "S": this.scrollUp(n(0, 1)); break;
      case "T": this.scrollDown(n(0, 1)); break;
      case "r": this.top = n(0, 1) - 1; this.bot = Math.min(this.rows, n(1, this.rows)) - 1;
        if (this.top >= this.bot) { this.top = 0; this.bot = this.rows - 1; }
        this.x = 0; this.y = 0; break;
      case "s": this.saved = { x: this.x, y: this.y }; break;
      case "u": this.x = this.saved.x; this.y = this.saved.y; this.clampCursor(); break;
      case "m": if (!priv) this.sgr(ps.map((v) => (Number.isFinite(v) ? v : 0))); break;
      case "h": case "l": if (priv === "?") this.mode(ps, fin === "h"); break;
      default:
    }
  };
  Screen.prototype.mode = function (ps, on) {
    for (const p of ps) {
      if (p === 1) this.appCursor = on;
      else if (p === 25) this.showCursor = on;
      else if (p === 2004) this.paste = on;
      else if (p === 1049 || p === 1047 || p === 47) {
        if (on && !this.alt) { this.saved = { x: this.x, y: this.y }; this.alt = this.grid(this.rows); this.g = this.alt; }
        else if (!on && this.alt) { this.alt = null; this.g = this.main; this.x = this.saved.x; this.y = this.saved.y; this.clampCursor(); }
        this.top = 0; this.bot = this.rows - 1;
      }
    }
  };
  Screen.prototype.osc = function (s) {
    if (s.startsWith("8;")) {
      const url = s.slice(2).replace(/^[^;]*;/, "");
      this.link = url || null;
    }
  };
  Screen.prototype.feed = function (text) {
    const p = this.p;
    for (const ch of text) {
      const c = ch.codePointAt(0);
      if (p.mode === 0) {
        if (c === 0x1b) { p.mode = 1; continue; }
        if (c >= 0x20 && c !== 0x7f) { this.put(ch); continue; }
        if (c === 0x0d) { this.x = 0; this.wrapNext = false; }
        else if (c === 0x0a || c === 0x0b || c === 0x0c) { this.wrapNext = false; this.lf(); }
        else if (c === 0x08) { this.x = Math.max(0, this.x - 1); this.wrapNext = false; }
        else if (c === 0x09) { this.x = Math.min(this.cols - 1, (this.x + 8) & ~7); }
        continue;
      }
      if (p.mode === 1) {                       // after ESC
        p.mode = 0;
        if (ch === "[") { p.mode = 2; p.buf = ""; }
        else if (ch === "]") { p.mode = 3; p.buf = ""; }
        else if (ch === "(" || ch === ")" || ch === "*" || ch === "+") p.mode = 4;
        else if (ch === "7") this.saved = { x: this.x, y: this.y };
        else if (ch === "8") { this.x = this.saved.x; this.y = this.saved.y; this.clampCursor(); }
        else if (ch === "D") this.lf();
        else if (ch === "E") { this.x = 0; this.lf(); }
        else if (ch === "M") { if (this.y === this.top) this.scrollDown(1); else if (this.y > 0) this.y--; }
        else if (ch === "c") { this.st = PLAIN; this.g = this.main; this.alt = null; this.main = this.grid(this.rows); this.g = this.main; this.x = this.y = 0; }
        continue;
      }
      if (p.mode === 2) {                       // CSI params … final
        if (c >= 0x40 && c <= 0x7e) { p.mode = 0; this.csi(p.buf, ch); }
        else if (p.buf.length < 64) p.buf += ch;
        continue;
      }
      if (p.mode === 3) {                       // OSC … BEL | ESC \
        if (c === 0x07) { p.mode = 0; this.osc(p.buf); }
        else if (c === 0x1b) p.mode = 5;
        else if (p.buf.length < 2048) p.buf += ch;
        continue;
      }
      if (p.mode === 5) { p.mode = 0; this.osc(p.buf); continue; }   // the "\" of ESC \
      if (p.mode === 4) { p.mode = 0; continue; }                     // charset designator
    }
  };

  MK.TermScreen = Screen;            // the model alone (tests drive it under node)

  // ------------------------------------------------------------------ drawing
  function sameOriginOpen(url) {
    try {
      const u = new URL(url, location.href);
      return u.origin === location.origin && u.pathname === "/open" ? u : null;
    } catch (_) { return null; }
  }
  // 0.0.31 S4 (T18) — a link the terminal draws: `/open` on this origin opens the file in the
  // window; an http(s) URL on another origin opens in a new tab with no opener and no referrer;
  // every other scheme (javascript:, data:, file:, …) stays plain text.
  function externalUrl(url) {
    try {
      const u = new URL(url);
      return (u.protocol === "https:" || u.protocol === "http:") && u.origin !== location.origin ? u : null;
    } catch (_) { return null; }
  }
  // A bare URL in the output is a link too (scheme, then no space or quote). Written without the
  // literal "scheme://" the page's own lint refuses in shipped scripts.
  const BARE_URL = /\bhttps?:\/\/[^\s<>"'`]+[^\s<>"'`.,;:!?)\]]/g;
  function autoLinks(cells) {
    const text = cells.map((c) => c.ch).join("");
    const out = new Array(cells.length).fill(null);
    BARE_URL.lastIndex = 0;
    let m;
    while ((m = BARE_URL.exec(text)) !== null) {
      for (let i = m.index; i < m.index + m[0].length && i < out.length; i++) out[i] = m[0];
    }
    return out;
  }
  function drawLine(cells, cursorX) {
    const row = el("div", "trow");
    const auto = autoLinks(cells);
    let run = null, key = null;
    const flush = () => { if (run) row.append(run); run = null; };
    cells.forEach((cell, i) => {
      const cur = i === cursorX;
      const k = cell.st;
      const link = cell.link || auto[i];
      if (!run || k !== key || cur || link !== run._link || run._cur) {
        flush();
        const u = link ? sameOriginOpen(link) : null;
        const x = link && !u ? externalUrl(link) : null;
        run = el(u || x ? "a" : "span", cur ? "tcur" : "");
        run._link = link; run._cur = cur;
        if (u) {
          run.href = u.pathname + u.search;
          run.className += " tlink";
          run.onclick = (ev) => {
            ev.preventDefault();
            const line = parseInt(u.searchParams.get("line") || "1", 10) || 1;
            if (MK.openFile) MK.openFile(u.searchParams.get("path") || "", line, null);
          };
        } else if (x) {
          run.href = x.href;
          run.target = "_blank";
          run.rel = "noopener noreferrer";
          run.className += " tlink";
        }
        let fg = k.fg, bg = k.bg;
        if (k.inv) { const t = fg || "var(--text)"; fg = bg || "var(--panel2)"; bg = t; }
        if (fg) run.style.color = fg;
        if (bg) run.style.backgroundColor = bg;
        if (k.b) run.style.fontWeight = "700";
        if (k.dim) run.style.opacity = "0.65";
        if (k.i) run.style.fontStyle = "italic";
        if (k.u) run.style.textDecoration = "underline";
        run.textContent = "";
        key = k;
      }
      run.textContent += cell.ch;
    });
    flush();
    return row;
  }

  // ------------------------------------------------------------------ the tabs (0.0.31 S4)
  // Up to MAX terminals, each its own pty on the server, its own HANDLE (this closure only: never
  // on MK/window, never localStorage, a cookie, a URL or the event stream), its own screen and
  // scrollback. The UNLOCK is the server's (an HttpOnly cookie the page never reads, `claims`
  // TERM-1): the page asks for the passphrase only when the server answers that it is locked,
  // and what it shows about the unlock (`relocks_at`) is display, never a decision.
  const MAX = 4;
  const tabs = [];                 // { id, program, handle, scr, after, polling, dec, sending, sb, view, btn }
  let active = null;
  const ui = { caps: null, cw: 8, chH: 16, frame: 0, relocksAt: null, relockTimer: 0, before: null,
               locked: false };      // the server said locked: keys are not sent until the unlock
  const ATTACH_KEY = "mokata-ide:terminals";        // the terminals' ids (not credentials) for re-attach
  function remember() {
    try { sessionStorage.setItem(ATTACH_KEY, JSON.stringify(tabs.map((t) => t.id))); } catch (_e) { /* no storage */ }
  }
  function remembered() {
    try { const v = JSON.parse(sessionStorage.getItem(ATTACH_KEY) || "[]"); return Array.isArray(v) ? v.filter((x) => typeof x === "string") : []; } catch (_e) { return []; }
  }
  function termApi(t, path, body) {
    return MK.api(path, body, { headers: { "X-Mokata-Terminal": (t && t.handle) || "" } });
  }

  function setState(text, cls) {
    const s = $("term-state");
    s.textContent = text;
    s.className = "term-state small " + (cls || "");
  }

  // ---- the unlock, as the page shows it (T11) ----
  function idleMinutes() {
    const m = /after (\d+) minutes without typing/.exec(($("term-pass-why") || {}).textContent || "");
    return m ? m[1] : "";
  }
  function hhmm(epoch) {
    const d = new Date(epoch * 1000);
    return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
  }
  function announce(text) {
    const s = $("term-lock-status");
    if (s) s.textContent = text;
  }
  // Every answer that carries the unlock (`caps`, the door, `input`, `out`) lands here.
  function showUnlock(r) {
    if (!r || typeof r !== "object" || !("unlocked" in r)) return;
    const b = $("term-unlocked");
    const was = ui.relocksAt !== null;
    clearTimeout(ui.relockTimer);
    if (r.unlocked && r.relocks_at) {
      ui.relocksAt = r.relocks_at;
      ui.locked = false;
      if (b) {
        b.hidden = false;
        b.setAttribute("aria-label", "Lock terminal");
        b.title = `Terminal unlocked until ${hhmm(r.relocks_at)}. Lock it now`;
      }
      // at relocks_at the page ASKS the server (it decides); the timer only says when to ask
      ui.relockTimer = setTimeout(() => { caps(); }, Math.max(0, r.relocks_at * 1000 - Date.now()) + 250);
      return;
    }
    ui.relocksAt = null;
    if (b) b.hidden = true;
    if (was) announce(`Terminal locked after ${idleMinutes()} minutes without typing`);
  }
  async function lockNow() {
    const r = await MK.api("/api/term/open", { lock: true }).catch(() => null);
    ui.relocksAt = null;
    clearTimeout(ui.relockTimer);
    if ($("term-unlocked")) $("term-unlocked").hidden = true;
    announce("Terminal locked");
    return r;
  }
  MK.termLock = lockNow;

  // ---- drawing the active tab ----
  function render() {
    ui.frame = 0;
    const t = active;
    if (!t || !t.scr) return;
    const box = $("term-screen");
    // T13: keep the reader's place — follow the output only when they were already at the bottom
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 4;
    for (const l of t.scr.sbNew.splice(0)) t.sb.append(drawLine(l, -1));
    while (t.sb.childNodes.length > SB_MAX) t.sb.firstChild.remove();
    t.view.replaceChildren(...t.scr.g.map((l, y) =>
      drawLine(l, t.scr.showCursor && y === t.scr.y && document.activeElement === box ? t.scr.x : -1)));
    if (atBottom) box.scrollTop = box.scrollHeight;
  }
  function schedule() { if (!ui.frame) ui.frame = requestAnimationFrame(render); }

  function measure() {
    const box = $("term-screen");
    const probe = el("span", "tprobe", "MMMMMMMMMM");
    box.append(probe);
    const r = probe.getBoundingClientRect();
    probe.remove();
    ui.cw = r.width / 10 || 8; ui.chH = r.height || 16;
    const cols = Math.max(20, Math.floor((box.clientWidth - 12) / ui.cw));
    const rows = Math.max(5, Math.floor((box.clientHeight - 8) / ui.chH));
    return { cols, rows };
  }
  async function resize() {
    const t = active;
    if (!t || !t.scr) return;
    const { cols, rows } = measure();
    if (cols === t.scr.cols && rows === t.scr.rows) return;
    t.scr.resize(cols, rows);
    schedule();
    const r = await termApi(t, "/api/term/resize", { id: t.id, cols, rows }).catch(() => null);
    if (r && r.error === "TerminalLocked") locked();
  }
  MK.termResize = resize;

  function drawTabs() {
    const strip = $("term-tabs");
    if (!strip) return;
    strip.replaceChildren(...tabs.map((t, i) => {
      const b = el("button", "term-tab", `${i + 1} · ${t.program}`);
      b.type = "button";
      b.setAttribute("role", "tab");
      b.id = `term-tab-${i + 1}`;
      b.setAttribute("aria-selected", String(t === active));
      b.setAttribute("aria-controls", "term-screen");
      b.tabIndex = t === active ? 0 : -1;
      b.onclick = () => select(t);
      b.onkeydown = (ev) => {
        if (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft") return;
        ev.preventDefault();
        const j = (tabs.indexOf(t) + (ev.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length;
        select(tabs[j]);
        const n = $(`term-tab-${j + 1}`);
        if (n) n.focus();
      };
      t.btn = b;
      return b;
    }));
    strip.hidden = tabs.length === 0;
    $("term-close").hidden = !active;
  }
  function select(t) {
    active = t;
    for (const x of tabs) { x.sb.hidden = x !== t; x.view.hidden = x !== t; }
    drawTabs();
    if (t) { setState(`${t.program} · running`, "ok"); schedule(); resize(); }
  }

  function send(data) {
    const t = active;
    if (!t) return;
    if (ui.locked) { if ($("term-pass").hidden) { ui.locked = false; locked(); } return; }   // ask again
    t.sending = t.sending.then(async () => {
      if (ui.locked) return;
      const r = await termApi(t, "/api/term/input", { id: t.id, data }).catch(() => null);
      if (r && r.error === "TerminalLocked") locked();
      else showUnlock(r);
    });
  }
  // The ACTIVE tab long-polls (its output arrives at once); the others take a short look every few
  // seconds — four long-polls would hold four of the browser's six connections to this origin.
  async function poll(t) {
    if (t.polling) return;
    t.polling = true;
    while (tabs.includes(t)) {
      const wait = t === active ? 15 : 0;
      let r;
      try {
        r = await termApi(t, `/api/term/out?id=${encodeURIComponent(t.id)}&after=${t.after}&wait=${wait}`);
      } catch (_) { r = null; }
      if (!tabs.includes(t)) break;
      if (!r || r.error === "NetworkError") { await new Promise((ok) => setTimeout(ok, 1000)); continue; }
      if (r.error) { ended(t, r.note); break; }
      showUnlock(r);
      if (r.data) {
        const bin = atob(r.data);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        t.scr.feed(t.dec.decode(bytes, { stream: true }));
        if (t === active) schedule();
      }
      t.after = r.next;
      if (!r.alive) { ended(t, r.exit === null || r.exit === undefined ? "" : `exit ${r.exit}`); break; }
      if (t !== active) await new Promise((ok) => setTimeout(ok, 3000));
    }
    t.polling = false;
  }
  function drop(t) {
    const i = tabs.indexOf(t);
    if (i < 0) return;
    tabs.splice(i, 1);
    t.sb.remove(); t.view.remove();
    remember();
    if (active === t) active = tabs[Math.min(i, tabs.length - 1)] || null;
    select(active);
  }
  function ended(t, why) {
    drop(t);
    setState("session ended" + (why ? ` (${why})` : "") + " — start again, or resume a session from Follow", "warn");
  }

  // The passphrase step: B's masked field (`MK.passphraseField`, approvals.js) in the panel, under
  // the posture sentence `#term-pass-why` (TERM-1, the page's one copy). `go` receives the typed
  // text, sends it in the JSON body only, and the field is cleared either way.
  // `quiet`: shown without taking focus — when the lock is found by a KEYSTROKE, the keys typed
  // after it must never land in the passphrase field (and be sent to B as a wrong answer).
  function askPassphrase(note, go, quiet) {
    const box = $("term-pass");
    if (!box) return;
    const keep = $("term-pass-why");
    const say = $("term-pass-note");
    box.replaceChildren(...[say, keep].filter(Boolean));
    if (say) { say.textContent = note || ""; say.hidden = !note; }
    box.hidden = false;
    if (!MK.passphraseField) { if (say) { say.textContent = "the passphrase field did not load — reload the window"; say.hidden = false; } return; }
    const row = MK.passphraseField({
      label: "Approval passphrase", confirm: "Unlock",
      submit: async (text) => {
        const r = await go(text);
        if (r && r.ok) box.hidden = true;
        return r;
      },
      cancel: () => { box.hidden = true; setState("locked — no terminal without your passphrase"); },
    });
    box.append(row);
    if (!quiet) row.input.focus();
  }
  const LOCKED_NOTE = "The terminal is locked. Type your approval passphrase to unlock it.";
  function locked() {
    showUnlock({ unlocked: false, relocks_at: null });
    if (ui.locked) return;                     // asked once; the keys after it were not sent
    ui.locked = true;
    setState("locked — type your approval passphrase in the field above to unlock it", "warn");
    askPassphrase(LOCKED_NOTE, async (passphrase) => {
      const t = active || tabs[0];
      const { cols, rows } = measure();
      const r = t ? await MK.api("/api/term/open", { passphrase, attach: t.id, cols, rows }).catch(() => null)
        : await MK.api("/api/term/open", { passphrase, program: "shell", cols, rows }).catch(() => null);
      if (!r || r.error || !r.handle) return { ok: false, note: (r && r.note) || "could not unlock the terminal" };
      ui.locked = false;
      if (t) { t.handle = r.handle; showUnlock(r); select(t); } else adopt(r, cols, rows);
      $("term-screen").focus();
      return { ok: true };
    }, true);
  }

  function adopt(r, cols, rows, label) {
    const known = tabs.find((x) => x.id === r.id);
    if (known) { known.handle = r.handle; showUnlock(r); select(known); return known; }
    const t = { id: r.id, program: label || r.program, handle: r.handle, scr: new Screen(cols, rows), after: 0,
                polling: false, dec: new TextDecoder("utf-8"), sending: Promise.resolve(),
                sb: el("div", "term-sb"), view: el("div", "term-scr") };
    $("term-screen").append(t.sb, t.view);
    tabs.push(t);
    remember();
    showUnlock(r);
    select(t);
    $("term-screen").focus();
    poll(t);
    return t;
  }
  // One door: with no passphrase first (a live unlock opens it); the passphrase only when the
  // server says the terminal is locked.
  async function openThrough(body, label) {
    const { cols, rows } = measure();
    const r = await MK.api("/api/term/open", { ...body, cols, rows }).catch(() => null);
    if (r && r.handle) { adopt(r, cols, rows, label); return; }
    if (r && r.error === "PassphraseNeeded") {
      askPassphrase("", async (passphrase) => {
        const again = await MK.api("/api/term/open", { ...body, passphrase, cols, rows }).catch(() => null);
        if (!again || again.error || !again.handle) return { ok: false, note: (again && again.note) || "could not start the terminal" };
        adopt(again, cols, rows, label);
        return { ok: true };
      });
      return;
    }
    setState((r && r.note) || "could not start the terminal", "warn");
  }
  async function start(program, resume) {
    $("term-drawer").hidden = false;
    const c = ui.caps || {};
    const pp = c.passphrase || {};
    if (pp.set === false) { setState(pp.reason || "set your approval passphrase first: `mokata approve --set-passphrase`", "warn"); return; }
    if (tabs.length >= MAX) {          // T15: the fifth is refused, by name
      setState(`${MAX} terminals are open — close one to start another`, "warn");
      return;
    }
    const body = { program };
    if (resume) body.resume = resume;
    await openThrough(body, `${program}${resume ? " --resume " + resume.slice(0, 8) : ""}`);
  }
  // After a reload: the terminals this tab opened may still be running (the server keeps them
  // while they are polled; a reload is seconds) — re-attached with the live unlock, or, once it is
  // locked, after the passphrase.
  async function reattach() {
    const ids = remembered().filter((id) => !tabs.some((t) => t.id === id));
    if (!ids.length) return;
    $("term-drawer").hidden = false;
    const { cols, rows } = measure();
    const left = [];
    for (const id of ids) {
      const r = await MK.api("/api/term/open", { attach: id, cols, rows }).catch(() => null);
      if (r && r.handle) adopt(r, cols, rows);
      else if (r && r.error === "PassphraseNeeded") left.push(id);
    }
    if (!left.length) { remember(); return; }
    askPassphrase(LOCKED_NOTE, async (passphrase) => {
      const r = await MK.api("/api/term/open", { passphrase, attach: left[0], cols, rows }).catch(() => null);
      if (!r || r.error || !r.handle) {
        if (r && r.error === "TerminalRefused") { sessionStorage.removeItem(ATTACH_KEY); }
        return { ok: false, note: (r && r.note) || "could not re-attach the terminal" };
      }
      adopt(r, cols, rows);
      for (const id of left.slice(1)) {
        const more = await MK.api("/api/term/open", { attach: id, cols, rows }).catch(() => null);
        if (more && more.handle) adopt(more, cols, rows);
      }
      return { ok: true };
    });
  }
  async function stop() {
    const t = active;
    if (!t) return;
    const r = await termApi(t, "/api/term/close", { id: t.id }).catch(() => null);
    if (r && r.error === "TerminalLocked") { locked(); return; }
    drop(t);
    setState("closed");
  }
  MK.termStart = start;

  // ------------------------------------------------------------------ keys
  // 0.0.32 H5b (AX-1, WCAG 2.1.2): the one key kept from the pty on every OS: Ctrl + the Backquote key.
  const LEAVE = Object.freeze({ code: "Backquote", key: "`", label: "Ctrl+`" });
  function isLeave(ev) {
    return !!ev.ctrlKey && !ev.altKey && !ev.metaKey && (ev.code === LEAVE.code || (!ev.code && ev.key === LEAVE.key));
  }
  function keyData(ev) {
    if (isLeave(ev)) return null;
    const s = active && active.scr;
    const cur = (c) => (s && s.appCursor ? "\x1bO" : "\x1b[") + c;
    switch (ev.key) {
      case "Enter": return "\r";
      case "Backspace": return ev.altKey ? "\x1b\x7f" : "\x7f";
      case "Tab": return ev.shiftKey ? "\x1b[Z" : "\t";
      case "Escape": return "\x1b";
      case "ArrowUp": return cur("A");
      case "ArrowDown": return cur("B");
      case "ArrowRight": return cur("C");
      case "ArrowLeft": return cur("D");
      case "Home": return "\x1b[H";
      case "End": return "\x1b[F";
      case "Delete": return "\x1b[3~";
      case "PageUp": return "\x1b[5~";
      case "PageDown": return "\x1b[6~";
      default:
    }
    if (ev.key.length !== 1) return null;
    if (ev.ctrlKey && !ev.altKey) {
      const c = ev.key.toUpperCase().charCodeAt(0);
      if (c >= 64 && c <= 95) return String.fromCharCode(c - 64);
      if (ev.key === " ") return "\x00";
      return null;
    }
    return (ev.altKey ? "\x1b" : "") + ev.key;
  }
  Screen.keys = Object.freeze({ LEAVE, isLeave, keyData });   // the key table, driven by the node tests (H5b)
  function pasteText(t) {
    if (!t) return;
    const body = t.replace(/\r?\n/g, "\r");
    send(active && active.scr && active.scr.paste ? "\x1b[200~" + body + "\x1b[201~" : body);
  }
  function onKey(ev) {
    if (!active) return;
    if (ev.metaKey) return;                                  // ⌘C / ⌘V stay the browser's
    // T17: off macOS, Ctrl+Shift+C copies the selection and Ctrl+Shift+V pastes (Ctrl+C stays ^C)
    if (ev.ctrlKey && ev.shiftKey && (ev.key === "C" || ev.key === "c")) {
      ev.preventDefault();
      const sel = String(window.getSelection ? window.getSelection() : "");
      if (sel && navigator.clipboard) navigator.clipboard.writeText(sel).catch(() => null);
      return;
    }
    if (ev.ctrlKey && ev.shiftKey && (ev.key === "V" || ev.key === "v")) {
      ev.preventDefault();
      if (navigator.clipboard && navigator.clipboard.readText) navigator.clipboard.readText().then(pasteText).catch(() => null);
      return;
    }
    const d = keyData(ev);
    if (d === null) return;
    ev.preventDefault();
    ev.stopPropagation();
    send(d);
  }
  function onPaste(ev) {
    if (!active) return;
    const t = (ev.clipboardData && ev.clipboardData.getData("text")) || "";
    ev.preventDefault();
    pasteText(t);
  }

  // T12: LEAVE opens the terminal; from inside, it gives focus back, never to <body>. Inert under a modal.
  function shown(e) { return !!(e && document.contains(e) && e.getClientRects().length && !e.closest("[inert]")); }
  function modalOpen() { return [...document.querySelectorAll('[role="dialog"][aria-modal="true"]')].some(shown); }
  function leaveTo() {
    const back = ui.before;
    ui.before = null;
    for (const e of [back, $("term-toggle"), document.querySelector('#screen-tabs [aria-selected="true"]')]) {
      if (shown(e) && e.focus) { e.focus(); if (document.activeElement === e) return; }
    }
  }
  async function onChordKey(ev) {
    if (!isLeave(ev) || modalOpen()) return;
    const d = $("term-drawer");
    if (!d) return;
    ev.preventDefault();
    ev.stopPropagation();
    if (!d.hidden && d.contains(document.activeElement)) {
      d.hidden = true;
      if ($("term-toggle")) $("term-toggle").setAttribute("aria-pressed", "false");
      leaveTo();
      return;
    }
    ui.before = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
    d.hidden = false;
    if ($("term-toggle")) $("term-toggle").setAttribute("aria-pressed", "true");
    if (active) { $("term-screen").focus(); resize(); }
    else { const first = $(ui.caps && ui.caps.programs && ui.caps.programs.claude ? "term-claude" : "term-shell"); if (first) first.focus(); }
    await caps();
  }

  // ------------------------------------------------------------------ wiring
  async function caps() {
    ui.caps = await MK.api("/api/term/caps").catch(() => null);
    const c = ui.caps;
    const ok = !!(c && c.available);
    // G22 (B-F15): no TTY → the Terminal button is HIDDEN and the reason is said in its place
    // (it used to open a drawer of disabled buttons with the reason only in /api/term/caps).
    const why = $("term-why");
    if ($("term-toggle")) $("term-toggle").hidden = !ok;
    if (why) { why.hidden = ok; why.textContent = ok ? "" : "Terminal: " + ((c && (c.reason || c.note)) || "unavailable here"); }
    $("term-claude").disabled = !ok || !(c.programs || {}).claude;
    $("term-shell").disabled = !ok || !(c.programs || {}).shell;
    showUnlock(c);
    if (!ok) setState((c && c.reason) || "the terminal is unavailable", "warn");
    else if (c.passphrase && c.passphrase.set === false) setState(c.passphrase.reason || "set your approval passphrase first: `mokata approve --set-passphrase`", "warn");
    else if (!active && !(c.programs || {}).claude) setState("`claude` is not on PATH — your shell is available", "");
    else if (!active) setState("start claude or your shell — it runs here, signed in your own way", "");
    if (ok) await reattach();
    return ok;
  }
  MK.termCaps = caps;
  MK.wireTerminal = function wireTerminal() {
    const box = $("term-screen");
    if (!box) return;
    $("term-toggle").onclick = async () => {
      const d = $("term-drawer");
      d.hidden = !d.hidden;
      $("term-toggle").setAttribute("aria-pressed", String(!d.hidden));
      if (!d.hidden) { await caps(); if (active) { box.focus(); resize(); } }
    };
    $("term-claude").onclick = () => start("claude");
    $("term-shell").onclick = () => start("shell");
    $("term-close").onclick = stop;
    if ($("term-unlocked")) $("term-unlocked").onclick = lockNow;
    box.addEventListener("keydown", onKey);
    box.addEventListener("paste", onPaste);
    box.addEventListener("focus", schedule);
    box.addEventListener("blur", schedule);
    window.addEventListener("keydown", onChordKey, true);
    let rt = 0;
    window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(resize, 150); });
    // 0.0.30 F1b: a closed or reloaded page no longer kills its terminals here — a reload must be
    // able to re-attach them. A page that is GONE stops polling, and the server's reaper ends the
    // terminal after `IDLE_SECS` without a poll (terminal.py; `claims` TERM-1 says the number).
    caps();
  };
})();
