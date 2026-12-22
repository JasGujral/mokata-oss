// mokata ide — ONE palette, five prefixes (0.0.26 P3, ID-PALETTE-FULL). Moved here from app.js's
// ⌘P and widened:
//
//   (none)  files — changed-in-this-session first, then the repo, then symbols (/api/quickopen)
//   @       symbols in the current file (its outline)
//   #       symbols in the whole workspace (the graph layer's symbol index — /api/quickopen "@")
//   :       a line in the current file
//   >       commands — every IDE command in the registry AND every /mokata:* command and skill
//   /       only the /mokata:* commands ("/spe", "/mokata:spe")
//
// Keys (all through the registry): ⌘P files (again: changed only) · ⌘K the palette (type `>` for
// commands, `:` for a line — 0.0.27 UX-SIMPLIFY removed the ⌘⇧P / ⌘G openers that did only that).
// Every command row shows its shortcut (which-key). A /mokata:* command is COPIED
// for the human to paste into their Claude Code session — the IDE never types into a session by
// itself (P2); the server's /api/context route carries references, never instructions.
// SAFETY: repo text and command descriptions enter the page through textContent only.
"use strict";

(function () {
  const MK = window.MK;
  const $ = (id) => (MK.$ ? MK.$(id) : null);
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  };

  // --------------------------------------------------------------------------- pure logic
  const PREFIX = { "@": "symbol", "#": "workspace", ":": "line", ">": "command", "/": "slash" };
  const LABEL = { files: "Go to", symbol: "Symbol", workspace: "Workspace", line: "Line",
                  command: "Command", slash: "mokata" };

  function parse(q) {
    const s = String(q || "");
    // P11: an absolute `/path/in/workspace.py:3` is a location, not a /command (a command is one
    // word after the slash; a path has another "/" or ends in :line[:col]).
    if (s.charAt(0) === "/" && /\/.*\/|:\d+(:\d+)?:?$/.test(s)) return { mode: "files", needle: s };
    const mode = PREFIX[s.charAt(0)];
    if (!mode) return { mode: "files", needle: s };
    let needle = s.slice(1);
    if (mode === "slash") needle = needle.replace(/^mokata:/i, "");
    return { mode, needle: needle.trim() };
  }

  // One rule, the server's: a case-insensitive subsequence. A prefix beats a substring beats a
  // scattered match; shorter wins a tie. null = no match.
  function score(needle, text) {
    const n = String(needle || "").toLowerCase(), t = String(text || "").toLowerCase();
    if (!n) return 0;
    const at = t.indexOf(n);
    if (at === 0) return 1000 - t.length * 0.1;
    if (at > 0) return (/[\s/:._-]/.test(t.charAt(at - 1)) ? 900 : 800) - at - t.length * 0.1;
    let j = 0, gaps = 0, last = -1;
    for (let i = 0; i < t.length && j < n.length; i++) {
      if (t.charAt(i) === n.charAt(j)) { if (last >= 0 && i !== last + 1) gaps++; last = i; j++; }
    }
    return j === n.length ? 400 - gaps * 5 - t.length * 0.1 : null;
  }

  // The `>` list: IDE commands (by title) and /mokata:* entries (by name or slash). A description
  // is not matched here (0.0.31 X1, RT-12): two words or more ask the router instead.
  // Ties go to what the human most likely wants: a mokata COMMAND, then an IDE command, then a skill.
  function rankCommands(needle, ide, slash) {
    const rows = [];
    for (const c of ide || []) {
      const s = score(needle, c.title);
      if (s !== null) rows.push({ type: "ide", s, tie: 1, c });
    }
    for (const c of slash || []) {
      let s = score(needle, c.name);
      if (s === null) s = score(needle, c.slash);
      if (s !== null) rows.push({ type: "slash", s, tie: c.kind === "command" ? 0 : 2, c });
    }
    rows.sort((a, b) => (b.s - a.s) || (a.tie - b.tie) ||
      String(a.c.title || a.c.name).localeCompare(String(b.c.title || b.c.name)));
    return rows;
  }

  function lineTarget(needle, total) {
    const m = /^(\d+)$/.exec(String(needle || "").trim());
    if (!m) return null;
    const n = Math.max(1, parseInt(m[1], 10));
    return total ? Math.min(n, total) : n;
  }

  // "Mod+Shift+F" -> "⌘⇧F" on a Mac, "Ctrl+Shift+F" elsewhere.
  function keyLabel(combo, mac) {
    if (!mac) return combo.replace(/^Mod\b/, "Ctrl");
    const sym = { Mod: "⌘", Alt: "⌥", Shift: "⇧" };
    return combo.split("+").map((p) => sym[p] || p).join("");
  }

  // Every mode the palette answers (the e2e asks each one: a mode added here is a mode it must cover).
  const MODES = Object.keys(LABEL);
  MK.palette = { parse, score, rankCommands, lineTarget, keyLabel, MODES };

  if (typeof document === "undefined" || !document.getElementById) return;   // node tests

  // --------------------------------------------------------------------------- state
  // `pressed`/`owed`/`shown`/`keep`: 0.0.28 D — the list is never replaced under the person's hand.
  // A press on a row and its release must meet the SAME element (two elements: the browser fires no
  // click), so an answer that lands while the button is down is held (`owed`) and drawn once it comes
  // up; and a refresh of the query already shown keeps the row the person picked (`keep`) instead of
  // jumping back to the first. Both were reached by the index's "done" re-ask (P32 `whenSymbols`).
  const pal = { open: false, changedOnly: false, rows: [], idx: 0, gen: 0, timer: 0,
                slash: null, outlines: {}, pressed: false, owed: false, shown: null, keep: null };
  const mac = typeof navigator !== "undefined" && /Mac|iP(hone|ad)/.test(navigator.platform || "");
  const ui = () => MK.ui || {};

  function currentPath() {
    const u = ui();
    if (u.mode === "navigate" && MK.nav && MK.nav.path) return MK.nav.path;
    const f = (u.files || [])[u.sel];
    if (u.mode === "review" && f && f.status !== "deleted") return f.path;
    return (MK.nav && MK.nav.path) || null;
  }

  function openPalette(prefix) {
    const inp = $("qo-input");
    if (!inp) return;
    if (!pal.open) { pal.open = true; pal.changedOnly = false; $("qo").hidden = false; }
    inp.value = prefix || "";
    inp.focus();
    inp.setSelectionRange(inp.value.length, inp.value.length);
    run();
  }
  // ⌘P: files; pressed again while the file list is open, the CHANGED files only.
  MK.openQuick = function openQuick() {
    if (pal.open && parse($("qo-input").value).mode === "files") {
      pal.changedOnly = !pal.changedOnly; run(); return;
    }
    openPalette("");
  };
  MK.openPalette = openPalette;
  // P6: Escape and a run command hand the keyboard back to where it was (never to <body>), so a
  // theme switch from the palette leaves focus on the editor; a jump to a file focuses its own view.
  // The ONE modal trap (app.js, H5b AX-2) does that hand-back, synchronously, as `hidden` flips.
  function close() {
    pal.open = false; $("qo").hidden = true; pal.shown = null; pal.owed = false; pal.pressed = false;
  }

  // --------------------------------------------------------------------------- rows
  function hl(text, needle) {
    const frag = document.createDocumentFragment();
    const ql = String(needle || "").toLowerCase();
    let j = 0;
    for (const ch of String(text)) {
      if (j < ql.length && ch.toLowerCase() === ql[j]) { frag.append(el("b", "m", ch)); j++; }
      else frag.append(document.createTextNode(ch));
    }
    return frag;
  }
  function section(box, title, note) {
    const h = el("div", "qo-sec"); h.append(el("h2", "", title));
    if (note) h.append(el("span", "dim small", note));
    box.append(h);
    const ul = el("ul", "qo-list"); box.append(ul); return ul;
  }
  function addRow(ul, li, act) {
    const k = pal.rows.length;
    li.onclick = (ev) => act(ev.altKey);
    li.onmousemove = () => { if (pal.idx !== k) { pal.idx = k; pal.keep = null; paint(); } };
    pal.rows.push({ li, act });
    ul.append(li);
  }
  function paint() {
    if (pal.keep !== null) {                           // a refresh: the picked row stays picked
      // kept until the row is drawn: it may be in a section drawn after the first paint (the
      // router's, 0.0.32 FR); a pick of the person's own (arrows, hover) drops it
      const k = pal.rows.findIndex((r) => r.li.textContent === pal.keep);
      if (k >= 0) { pal.idx = k; pal.keep = null; }
    }
    pal.rows.forEach((r, k) => r.li.classList.toggle("active", k === pal.idx));
    const cur = pal.rows[pal.idx];
    if (cur) cur.li.scrollIntoView({ block: "nearest" });
  }
  function fileRow(path, needle) {
    const [dir, name] = MK.splitPath(path);
    const li = el("li", "qo-row"); const nm = el("span", "nm mono");
    nm.append(hl(name, needle), el("span", "dim small", "  " + dir)); li.append(nm);
    return li;
  }
  function symRow(s, needle, where) {
    const li = el("li", "qo-row");
    li.append(el("span", "kind", s.kind === "class" ? "cls" : s.kind === "method" ? "m" : "fn"));
    const nm = el("span", "nm mono"); nm.append(hl(s.name, needle)); li.append(nm);
    li.append(el("span", "dim small mono", where));
    if (s.basis && MK.basisBadge) li.append(MK.basisBadge(s.basis));
    return li;
  }

  const HINT = {
    files: "↵ open (diff if changed, else file) · ⌥↵ the file, not the diff · ⌘P again: changed only",
    symbol: "↵ jump to the symbol in this file", workspace: "↵ open the definition",
    line: "↵ go to the line", command: "↵ run · a /mokata: command is copied for your session",
    slash: "↵ copy the command for your Claude Code session",
  };
  function paintChrome(mode) {
    $("qo-label").textContent = LABEL[mode];
    const legend = $("qo-prefixes"); legend.replaceChildren();
    const parts = [["", "files", "files"], ["@", "symbol", "symbol"], ["#", "workspace", "workspace"],
                   [":", "line", "line"], [">", "command", "command"]];
    parts.forEach(([p, m, word], i) => {
      if (i) legend.append(" · ");
      const s = el(m === mode ? "b" : "span", m === mode ? "on" : "", p ? p + " " + word : word);
      legend.append(s);
    });
    const hint = $("qo-hint"); hint.replaceChildren();
    hint.append(el("span", "", HINT[mode]));
    $("qo-matcher").textContent = "";
  }
  function empty(box, text) { box.append(el("p", "empty", text)); }

  // --------------------------------------------------------------------------- modes
  // 0.0.32 FR (FRESH-HAS-SIDE-EFFECTS): two names, two contracts. `rc.stale()` only ASKS "has a
  // newer query started?" and writes nothing — ask it after every await. `rc.claimBox()` CLEARS the
  // result box for this run's answer: a runner calls it ONCE, before its first row, as the condition
  // of an early return (false = stale, or a press holds the list). tests/test_fr_claim_box_once.py
  // holds every static script to that; the 0.0.31 cut's second clear wiped the `>` list's own rows.
  const RUNNERS = { files: runFiles, symbol: runSymbol, workspace: runWorkspace, line: runLine,
                    command: runCommands, slash: runCommands };

  async function run() {
    const gen = ++pal.gen;
    const q = $("qo-input").value;
    const { mode, needle } = parse(q);
    paintChrome(mode);
    const box = $("qo-results");
    let claimed = false;
    const stale = () => gen !== pal.gen;
    const rc = {
      gen, q, mode, box, stale,
      claimBox() {
        if (stale()) return false;
        if (pal.pressed) { pal.owed = true; return false; }          // drawn when the button comes up
        const cur = pal.rows[pal.idx];
        pal.keep = q === pal.shown && cur ? cur.li.textContent : null;
        pal.shown = q; pal.owed = false;
        box.dataset.q = q;                             // the query this list answers (the e2e waits on it)
        box.replaceChildren(); pal.rows = []; pal.idx = 0;
        claimed = true;
        return true;
      },
    };
    await RUNNERS[mode](rc, needle);
    // the page has finished answering `q` (every section drawn): the e2e waits on this, never a sleep
    if (claimed && !stale()) box.dataset.settled = q;
  }

  async function runFiles(rc, needle) {
    const u = ui();
    const changed = (u.files || []).filter((f) => f.status !== "deleted").map((f) => f.path);
    const res = await MK.api("/api/quickopen", { q: needle, changed }).catch(() => null);
    if (!res || !rc.claimBox()) return;
    const box = rc.box;
    if (pal.changedOnly) { res.files = []; res.symbols = []; }
    await locatorRow(rc, needle);
    if (rc.stale()) return;
    if ((res.changed || []).length) {
      const ul = section(box, u.focus ? "Changed in this session" : "Changed", "always ranked first");
      for (const r of res.changed) {
        const f = (u.files || []).find((x) => x.path === r.path) || { status: "modified", added: 0, removed: 0 };
        const li = fileRow(r.path, needle);
        const letter = (MK.ST_LETTER || {})[f.status] || "M";
        li.prepend(el("span", "seen-dot" + (MK.isSeen && MK.isSeen(f) ? " seen" : "")), el("span", "st st-" + letter, letter));
        const im = (u.impact || {})[r.path];
        if (im && im.status === "untested") li.append(el("span", "risk", "untested"));
        li.append(el("span", "n-add mono small", `+${f.added}`), el("span", "n-del mono small", `−${f.removed}`), el("span", "dim small", "↵ diff"));
        addRow(ul, li, (alt) => {
          close();
          if (alt && MK.openFile) { MK.openFile(r.path, 1, null); return; }
          const i = (u.files || []).findIndex((x) => x.path === r.path);
          MK.setMode("review"); if (i >= 0) MK.showFile(i);
        });
      }
    }
    if ((res.files || []).length) {
      const ul = section(box, "Files");
      for (const r of res.files) addRow(ul, fileRow(r.path, needle), () => { close(); MK.openFile(r.path, 1, null); });
    }
    if ((res.symbols || []).length) {
      const ul = section(box, "Symbols", "# for symbols only");
      for (const s of res.symbols) addRow(ul, symRow(s, needle, `${s.path}:${s.line}`), () => { close(); MK.openFile(s.path, s.line, s.name); });
    }
    if (res.symbols_note && !pal.changedOnly) section(box, "Symbols", res.symbols_note);
    if (needle.trim() && !pal.changedOnly) {
      const ul = section(box, "Text");
      const li = el("li", "qo-row"); li.append(el("span", "", `Search the repo for “${needle}”`));
      addRow(ul, li, () => { close(); if (MK.openSearch) MK.openSearch(needle); });
    }
    if (!pal.rows.length) empty(box, res.error ? `could not search: ${res.note || res.error}` : "No match.");
    paint();
    $("qo-matcher").textContent = res.matcher ? `matcher: ${res.matcher}${res.matcher === "python-floor" ? " (built-in)" : ""}${pal.changedOnly ? " · changed only" : ""}` : "";
    if (res.symbols_state === "building" && !pal.changedOnly) whenSymbols(rc);
  }

  // 0.0.27 P11 — a pasted `path:line:col` (src/a.py:42:7, /abs/in/workspace/a.py:3, C:\\x\\y.py:3:1)
  // is a place, not a search: the server parses and contains it, and the row says where it goes —
  // or why it will not (a path outside the workspace is refused, never opened).
  async function locatorRow(rc, needle) {
    if (!MK.locatorLooks || !MK.locatorLooks(needle)) return;
    const r = await MK.api("/api/locate", { text: needle }).catch(() => null);
    if (rc.stale() || !r) return;
    const box = rc.box;
    const ul = section(box, "Location");
    const li = el("li", "qo-row");
    if (r.error) {
      li.append(el("span", "dim", `Not opened — ${r.note || r.error}`));
      ul.append(li);
      return;
    }
    li.append(el("span", "nm mono", `${r.path}:${r.line}${r.col ? ":" + r.col : ""}`), el("span", "dim small", "  ↵ open here"));
    addRow(ul, li, () => { close(); MK.openLocator(needle); });
  }

  // P32 — the symbol index builds as an Activity job (n/N files there): the palette asks again when
  // that job is DONE, from the event stream, instead of polling every 1.5 s while it is open.
  function whenSymbols(rc) {
    if (!MK.jobs || pal.waitingSymbols === rc.gen) return;
    pal.waitingSymbols = rc.gen;
    const again = () => { if (!rc.stale() && pal.open) run(); };
    const running = MK.jobs.all().some((j) => j.kind === "index.symbols" && ["queued", "running", "partial"].includes(j.state));
    // Not seen running yet (its first event is on its way): one more ask shortly, never a loop.
    if (running) MK.jobs.whenDone("index.symbols", again); else setTimeout(again, 1500);
  }

  // `#`: the WORKSPACE symbols. There is no public graph `definitions()` accessor in this build,
  // so this asks the ⌘P symbol index (the graph layer's, AST floor beneath) through /api/quickopen
  // with its symbols-only form "@x" — every row still carries its basis.
  async function runWorkspace(rc, needle) {
    const res = needle ? await MK.api("/api/quickopen", { q: "@" + needle, changed: [] }).catch(() => null) : {};
    if (!res || !rc.claimBox()) return;
    const box = rc.box;
    if (!needle) { empty(box, "Type a symbol name — every definition in the workspace."); return; }
    if ((res.symbols || []).length) {
      const ul = section(box, "Workspace symbols");
      for (const s of res.symbols) addRow(ul, symRow(s, needle, `${s.path}:${s.line}`), () => { close(); MK.openFile(s.path, s.line, s.name); });
    }
    if (res.symbols_note) section(box, "Symbols", res.symbols_note);
    if (!pal.rows.length && !res.symbols_note) empty(box, res.error ? `could not search: ${res.note || res.error}` : "No symbol matches.");
    paint();
    if (res.symbols_state === "building") whenSymbols(rc);
  }

  async function runSymbol(rc, needle) {
    const path = currentPath();
    let ol = !path ? null : MK.nav && MK.nav.path === path && MK.nav.outline ? MK.nav.outline : pal.outlines[path];
    if (path && !ol) {
      ol = await MK.api("/api/outline?path=" + encodeURIComponent(path)).catch(() => null);
      if (ol && !ol.error) pal.outlines[path] = ol;
    }
    if (!rc.claimBox()) return;
    const box = rc.box;
    if (!path) { empty(box, "Open a file first — or type # to search every file's symbols."); return; }
    const syms = ((ol && ol.symbols) || [])
      .map((s) => ({ s, sc: score(needle, s.name) })).filter((r) => r.sc !== null);
    if (needle) syms.sort((a, b) => b.sc - a.sc || a.s.line - b.s.line);
    if (syms.length) {
      const ul = section(box, "In " + path);
      for (const { s } of syms) addRow(ul, symRow({ ...s, basis: ol.basis }, needle, ":" + s.line), () => { close(); MK.openFile(path, s.line, s.name); });
    }
    if (!pal.rows.length) empty(box, ol && ol.note ? ol.note : "No symbol matches in this file.");
    paint();
  }

  async function runLine(rc, needle) {
    if (!rc.claimBox()) return;
    const box = rc.box;
    const path = currentPath();
    if (!path) { empty(box, "Open a file first, then : and a line number."); return; }
    const text = MK.nav && MK.nav.path === path && MK.nav.file && typeof MK.nav.file.text === "string" ? MK.nav.file.text : null;
    const total = text === null ? 0 : text.split("\n").length - (text.endsWith("\n") ? 1 : 0);
    const n = lineTarget(needle, total);
    if (n === null) { empty(box, `Type a line number${total ? ` (1–${total})` : ""} in ${path}.`); return; }
    const ul = section(box, "Line");
    const li = el("li", "qo-row"); li.append(el("span", "nm mono", `Go to line ${n}`), el("span", "dim small mono", path));
    addRow(ul, li, () => { close(); MK.openFile(path, n, null); });
    paint();
  }

  async function loadSlash() {
    if (pal.slash) return pal.slash;
    const res = await MK.api("/api/palette/commands").catch(() => null);
    if (res && Array.isArray(res.commands)) pal.slash = res;
    return pal.slash || { commands: [], how: "", joined: null };
  }

  function keysOf(c) { return (c.keys || []).map((k) => keyLabel(k, mac)); }

  async function runCommands(rc, needle) {
    const slashOnly = rc.mode === "slash";
    const sl = await loadSlash();
    if (!rc.claimBox()) return;
    const box = rc.box;
    const ide = slashOnly || !window.mokataIDE ? [] : window.mokataIDE.commands();
    const rows = rankCommands(needle, ide, sl.commands);
    const ulIde = rows.some((r) => r.type === "ide") && !needle ? section(box, "IDE") : null;
    const ulMk = rows.some((r) => r.type === "slash") && !needle ? section(box, "mokata", "paste into your Claude Code session") : null;
    const ulAll = needle ? section(box, "Commands") : null;
    for (const r of rows) {
      const li = el("li", "qo-row");
      if (r.type === "ide") {
        const nm = el("span", "nm"); nm.append(hl(r.c.title, needle)); li.append(nm);
        li.append(el("span", "dim small", r.c.feature));
        for (const k of keysOf(r.c)) li.append(el("kbd", "", k));
        addRow(ulAll || ulIde, li, () => { close(); window.mokataIDE.run(r.c.id); });
      } else {
        const nm = el("span", "nm mono"); nm.append(hl(r.c.slash, needle)); li.append(nm);
        li.append(el("span", "dim small desc", r.c.description));
        if (r.c.kind === "skill") li.append(el("span", "tag", "skill"));
        if (r.c.gated) { const g = el("span", "tag gate", "gate"); g.title = "this command's file declares a gate"; li.append(g); }
        addRow(ulAll || ulMk, li, () => { close(); copySlash(r.c.slash, sl); });
      }
    }
    paint();                                    // the local rows never wait on the router
    // the box is claimed once, above: past an await, ask only `rc.stale()`
    await suggested(rc, needle, sl);
    if (rc.stale()) return;
    if (!pal.rows.length) empty(box, "No command matches.");
    paint();
  }

  // RT-12 — two words or more: up to 3 "Suggested" rows from the router (the same answer as
  // `mokata suggest`), or its two nearest when it is not sure. Copied on pick, never sent (P2).
  async function suggested(rc, needle, sl) {
    const words = String(needle || "").trim().split(/\s+/).filter(Boolean);
    if (words.length < 2) return;
    const res = await MK.api("/api/palette/route?q=" + encodeURIComponent(needle)).catch(() => null);
    if (rc.stale() || !res) return;
    const box = rc.box;
    const sure = res.status === "match" && (res.candidates || []).length > 0;
    const picks = sure ? res.candidates.slice(0, 3)
      : (res.nearest || []).slice(0, 2).map((n) => ({ name: n, invocation: "/mokata:" + n, why: res.separator || "" }));
    if (!picks.length) return;
    const ul = section(box, sure ? "Suggested" : "Nearest", "the router's answer — paste it into your Claude Code session");
    for (const p of picks) {
      const slash = p.invocation || ("/mokata:" + p.name);
      const li = el("li", "qo-row");
      li.append(el("span", "nm mono", slash));
      if (p.why) li.append(el("span", "dim small desc", p.why));
      addRow(ul, li, () => { close(); copySlash(slash, sl); });
    }
  }

  // --------------------------------------------------------------------------- copy + toast
  function copyText(text) {
    if (typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).then(() => true, () => legacyCopy(text));
    }
    return Promise.resolve(legacyCopy(text));
  }
  function legacyCopy(text) {
    const ta = el("textarea"); ta.value = text; ta.setAttribute("readonly", "");
    ta.style.position = "fixed"; ta.style.opacity = "0"; document.body.append(ta); ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (_e) { ok = false; }
    ta.remove();
    return ok;
  }
  function copySlash(slash, sl) {
    copyText(slash).then((ok) => {
      const who = sl.joined ? ` (following: ${String(sl.joined).slice(0, 8)})` : "";
      toast(ok ? `Copied ${slash} — paste it into your Claude Code session${who}.`
               : `Run ${slash} in your Claude Code session${who} — the copy was blocked by the browser.`);
    });
  }
  let toastTimer = 0;
  function toast(text) {
    let t = $("pal-toast");
    if (!t) { t = el("div", "pal-toast"); t.id = "pal-toast"; t.setAttribute("role", "status"); document.body.append(t); }
    t.textContent = text; t.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 6000);
  }
  MK.toast = toast;
  MK.copyText = copyText;

  // --------------------------------------------------------------------------- wiring
  MK.wirePalette = function wirePalette() {
    $("qo-open").onclick = () => MK.openQuick();
    $("qo-input").oninput = () => { clearTimeout(pal.timer); pal.timer = setTimeout(run, 70); };
    $("qo").onclick = (ev) => { if (ev.target === $("qo")) close(); };
    // a press in the list holds any answer that lands before the button comes up; it is drawn a task
    // AFTER the release, so the click (dispatched with the mouseup) reaches the row it was pressed on
    $("qo-results").addEventListener("mousedown", (ev) => { if (ev.button === 0) pal.pressed = true; });
    const released = () => {
      if (!pal.pressed) return;
      pal.pressed = false;
      setTimeout(() => { if (pal.owed) { pal.owed = false; if (pal.open) run(); } }, 0);
    };
    for (const type of ["mouseup", "dragend", "pointercancel"]) document.addEventListener(type, released, true);
    // a press whose release this page never saw (it came up outside the window) ends at the next
    // move with no button down: it must not hold the list for good
    document.addEventListener("mousemove", (ev) => { if (!(ev.buttons & 1)) released(); }, true);
    // ...nor at a window that lost focus or a page that was hidden: neither gets the mouseup back
    window.addEventListener("blur", released);
    document.addEventListener("visibilitychange", released);
    // The palette's own keys, on its input: handled (and preventDefault'ed) here before the
    // registry and app.js see them.
    $("qo-input").addEventListener("keydown", (ev) => {
      if (!pal.open) return;
      if (ev.key === "Escape") { ev.preventDefault(); close(); }
      else if (ev.key === "ArrowDown") { ev.preventDefault(); pal.keep = null; pal.idx = Math.min(pal.rows.length - 1, pal.idx + 1); paint(); }
      else if (ev.key === "ArrowUp") { ev.preventDefault(); pal.keep = null; pal.idx = Math.max(0, pal.idx - 1); paint(); }
      else if (ev.key === "Enter") { ev.preventDefault(); const r = pal.rows[pal.idx]; if (r) r.act(ev.altKey); }
    });
  };

  window.mokataIDE.register({
    id: "palette",
    commands: [
      { id: "palette.open", title: "Palette: files, @symbols, #workspace, :line, >commands",
        keys: "Mod+K", inFields: true, run: () => openPalette("") },
      { id: "palette.symbol", title: "Go to symbol in this file…", run: () => openPalette("@") },
      { id: "palette.workspace", title: "Go to symbol in the workspace…", run: () => openPalette("#") },
      { id: "palette.mokata", title: "mokata: run a /mokata: command…", run: () => openPalette("/") },
    ],
  });
})();
