// mokata ide — the approval card (0.0.26 P38, APPROVE-IN-IDE; PRD G6 / R29).
//
// A durable write an agent proposed is waiting on you. The card shows it IN FULL (the same render
// `mokata approve <id>` prints), the exact command that decides it in a terminal (Copy), and
// Approve / Reject here: 0.0.30 TR-1 (J15) — you type your APPROVAL PASSPHRASE into a masked field
// (`MK.passphraseField`, reusable: the IDE terminal tier uses the same component). The pairing token
// alone can never approve, and nothing the window or a terminal shows can stand in for the secret.
// The field is cleared on every answer; the passphrase is never echoed back. It updates live when the
// decision lands from anywhere (a terminal, another window) and then shows the audit-ledger row.
//
// REUSABLE: `MK.approvalCard(card, opts)` builds one card from a /api/approvals card (or from any
// {proposal_id, command} a gated action answered with — P31's worktree merge, P21's gated merge:
// pass `{ proposal_id }` and it fetches the rest). `opts.onDecided(result)` runs after a decision.
// SAFETY: repo text goes in through textContent only.
"use strict";

(function () {
  const MK = window.MK;
  if (!MK || typeof document === "undefined" || !document.getElementById) return;
  const el = MK.el;
  const A = { tty: { available: false, reason: "" }, pending: [], decided: new Map(), seq: 0 };

  function copyBtn(label, text) {
    const b = el("button", "btn ghost small", label);
    b.type = "button";
    b.title = text;
    b.onclick = () => {
      const done = () => { b.textContent = "Copied"; setTimeout(() => { b.textContent = label; }, 1800); };
      if (navigator.clipboard) navigator.clipboard.writeText(text).then(done, () => { b.textContent = text; });
      else b.textContent = text;
    };
    return b;
  }

  // ---------------------------------------------------------------------------- the masked field
  // REUSABLE (lane F, the IDE terminal tier): `MK.passphraseField({ label, confirm, submit, cancel })`
  // returns a row with a labelled `type=password` input (autocomplete off), a Confirm and a Cancel.
  // `submit(text)` returns a Promise of `{ ok, note }`; the input is CLEARED on every answer, a refusal
  // is shown in a status line tied to the input by `aria-describedby`, and focus stays in the field.
  let pfSeq = 0;
  function passphraseField(opts) {
    const o = opts || {};
    const id = "pf-" + (++pfSeq);
    const row = el("div", "row pf-row");
    const lab = el("label", "pf-label small", o.label || "Approval passphrase");
    lab.htmlFor = id;
    const inp = el("input", "pf-input mono");
    inp.type = "password";
    inp.id = id;
    inp.autocomplete = "off";
    inp.spellcheck = false;
    inp.setAttribute("autocapitalize", "off");
    const err = el("p", "small pf-error bad");
    err.id = id + "-err";
    err.setAttribute("role", "alert");
    err.hidden = true;
    inp.setAttribute("aria-describedby", err.id);
    const busy = { on: false };
    async function go() {
      if (busy.on) return;
      const text = inp.value;
      inp.value = "";                                  // cleared on every answer, right or wrong
      if (!text) { err.textContent = "type your approval passphrase"; err.hidden = false; inp.setAttribute("aria-invalid", "true"); inp.focus(); return; }
      busy.on = true;
      const r = await Promise.resolve(o.submit ? o.submit(text) : { ok: false, note: "" })
        .catch((e) => ({ ok: false, note: String(e) }));
      busy.on = false;
      if (r && r.ok) { err.hidden = true; inp.removeAttribute("aria-invalid"); return; }
      err.textContent = (r && r.note) || "refused";
      err.hidden = false;
      inp.setAttribute("aria-invalid", "true");
      inp.focus();                                      // focus is kept in the field after a refusal
    }
    const confirmBtn = el("button", "btn small", o.confirm || "Confirm");
    confirmBtn.type = "button";
    confirmBtn.onclick = go;
    const cancelBtn = el("button", "btn ghost small pf-cancel", "Cancel");
    cancelBtn.type = "button";
    cancelBtn.onclick = () => { inp.value = ""; if (o.cancel) o.cancel(); };
    inp.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); go(); } });
    row.append(lab, inp, confirmBtn, cancelBtn, err);
    row.input = inp;
    return row;
  }
  MK.passphraseField = passphraseField;

  function ago(secs) { return secs < 90 ? `${Math.round(secs)} s` : `${Math.round(secs / 60)} min`; }

  function ledgerLines(rows) {
    const ul = el("ul", "ap-ledger small mono");
    for (const r of rows || []) {
      ul.append(el("li", "", `#${r.seq} · ${r.at || ""} · ${r.decision} by ${r.actor || r.approved_by || "?"}`
        + (r.decision === "redeemed" ? (r.committed ? " · committed" : " · not committed") : "")
        + (r.entry_hash ? ` · ${String(r.entry_hash).slice(0, 12)}` : "")));
    }
    return ul;
  }

  // ---------------------------------------------------------------------------- one card
  function approvalCard(c, opts) {
    const o = opts || {};
    const box = el("div", "ap-card");
    box.dataset.pid = c.proposal_id;
    // a repaint hands a card's note over to its replacement while the proposal's status is the
    // same ("Cancelled - nothing was decided" must not vanish on the next live reload)
    const kept = o.note && o.note.status === c.status ? o.note : null;
    const st = { c, phase: "idle", decision: null, note: kept ? kept.text : "", bad: kept ? kept.bad : false };

    function render() {
      const cc = st.c;
      box.replaceChildren();
      box.className = "ap-card st-" + (cc.status || "proposed");
      const head = el("div", "ap-head");
      head.tabIndex = -1;                               // focus returns here after a decision
      head.append(el("b", "", cc.tool || "write"), el("span", "mono small", " " + cc.proposal_id));
      const badge = el("span", "ap-badge", cc.status === "proposed" ? "waiting on you" : cc.status || "");
      head.append(badge);
      if (cc.decidable && cc.expires_in) head.append(el("span", "dim small", ` · expires in ${ago(cc.expires_in)}`));
      box.append(head);
      if (cc.summary) box.append(el("p", "small", cc.summary));
      if (cc.render) { const pre = el("pre", "ap-render mono small", cc.render); box.append(pre); }
      if (!cc.decidable) {
        box.append(el("p", "small", cc.status === "approved" ? "Approved — the agent may now commit it once."
          : cc.status === "used" ? "Committed — the approval was used."
          : cc.status === "rejected" ? "Rejected — it will not be written."
          : cc.status === "expired" ? "Expired — ask the agent to re-run the write to see it again." : ""));
        if (cc.ledger && cc.ledger.length) { box.append(el("div", "small dim", "audit ledger")); box.append(ledgerLines(cc.ledger)); }
        return;
      }
      if (cc.status === "approved") box.append(el("p", "small", "Approved — the agent may now commit it once. You can still reject it until then."));
      if (cc.ledger && cc.ledger.length) { box.append(el("div", "small dim", "audit ledger")); box.append(ledgerLines(cc.ledger)); }
      const acts = el("div", "row ap-acts");
      if (A.tty.available) {
        if (st.phase === "idle") {
          if (cc.status !== "approved") acts.append(btn("Approve", "btn", () => ask("approve")));
          acts.append(btn("Reject", "btn ghost", () => ask("reject")));
        }
      }
      acts.append(copyBtn("Copy approve command", cc.command), copyBtn("Copy reject command", cc.reject_command));
      // 0.0.27 P46 — before a gated MERGE: a one-click OFFER of a cited explanation. Never a gate:
      // it asks Claude Code for a page and changes nothing about this approval.
      if (/merge/.test(cc.tool || "") && MK.explain) acts.append(btn("Explain changes", "btn ghost",
        () => { window.mokataIDE.show("explain"); MK.explain.ask(MK.ui.focus ? "session " + MK.ui.focus : "live"); }));
      box.append(acts);
      if (!A.tty.available) box.append(el("p", "small dim ap-why", A.tty.reason || "Approve in your terminal:"),
        el("code", "ap-cmd", cc.command));
      // While the passphrase is being typed, Approve/Reject are hidden (no double ask); Cancel is
      // the user's way out and never waits on a timer.
      if (st.phase === "secret") {
        st.field = passphraseField({
          label: `Approval passphrase to ${st.decision} ${cc.proposal_id}`,
          confirm: st.decision === "approve" ? "Confirm approve" : "Confirm reject",
          submit: send, cancel: () => backToIdle("Cancelled - nothing was decided here."),
        });
        box.append(st.field);
      }
      if (st.note) box.append(el("p", "small ap-note" + (st.bad ? " bad" : ""), st.note));
    }

    function btn(label, cls, fn) { const b = el("button", cls + " small", label); b.type = "button"; b.onclick = fn; return b; }

    // 0.0.27 PINS-UI (DEFLAKE L1): while the passphrase is being typed, live reloads keep this card
    // as it is (paint() skips a busy card), so leaving that state must catch up: a decision made in a
    // terminal meanwhile is shown at once. Focus goes to the card's first action, never to <body>.
    function backToIdle(note, bad) {
      const had = box.contains(document.activeElement);
      st.phase = "idle"; st.note = note; st.bad = !!bad; st.field = null;
      render();
      const again = had ? box.querySelector(".ap-acts button") : null;
      if (again) again.focus();
      reload();
    }

    function ask(decision) {
      st.decision = decision; st.phase = "secret"; st.note = ""; st.bad = false;
      render();
      if (st.field && st.field.input) st.field.input.focus();
    }

    // the passphrase goes to the server once and is dropped; the answer never carries it
    async function send(passphrase) {
      const r = await MK.api("/api/approvals/decide", { id: st.c.proposal_id, decision: st.decision, passphrase })
        .catch((e) => ({ error: "unreachable", note: String(e) }));
      if (!r || r.error) {
        if (r && (r.error === "Locked" || r.error === "NoPassphrase")) {
          A.tty = { available: false, reason: r.note };
          backToIdle(r.note, true);
          return { ok: true };                           // the field is gone; the card says why
        }
        if (r && (r.error === "NotDecidable" || r.error === "UnknownProposal")) {
          backToIdle(r.note, true);                      // decided elsewhere: the card catches up
          return { ok: true };
        }
        return { ok: false, note: (r && r.note) || "refused" };
      }
      st.phase = "idle"; st.bad = false; st.note = r.message; st.field = null;
      if (r.proposal) st.c = Object.assign({}, r.proposal, { ledger: r.ledger });
      A.decided.set(st.c.proposal_id, st.c);          // stays on screen with its ledger row
      render();
      const head = box.querySelector(".ap-head");
      if (head) head.focus();                          // WCAG: focus returns to the card's heading
      if (o.onDecided) o.onDecided(r);
      reload();
      return { ok: true };
    }

    box.busy = () => st.phase !== "idle";
    box.note = () => (st.note ? { text: st.note, bad: st.bad, status: st.c.status } : null);
    box.update = (c2) => { st.c = Object.assign({}, st.c, c2); render(); };
    if (!c.render) {
      // A gated action handed us only an id: fetch the card in full.
      MK.api("/api/approvals?id=" + encodeURIComponent(c.proposal_id)).then((d) => { if (d && d.one) box.update(d.one); }).catch(() => null);
    }
    render();
    return box;
  }
  MK.approvalCard = approvalCard;

  // ---------------------------------------------------------------------------- the waiting bar
  // 0.0.27 UX-SIMPLIFY (§5 #23): ONE place a decision waiting on you is shown — the bar under the
  // top bar (#waiting). It holds the approval cards (above) and the sessions' needs-you queue
  // (sessions.js hands it over, risk-sorted). A queue item that IS a pending approval (same
  // command) is shown once, as its card. The bar is hidden when nothing waits.
  const W = { needs: [], open: false };
  const $ = (id) => document.getElementById(id);

  function needsOnly() {
    const cmds = new Set(A.pending.map((c) => c.command).filter(Boolean));
    const ids = new Set(A.pending.map((c) => c.proposal_id));
    return W.needs.filter((q) => {
      const d = q.detail || {};
      return !(d.command && cmds.has(d.command)) && !(d.proposal_id && ids.has(d.proposal_id));
    });
  }

  function needsItem(q) {
    const li = el("li", "wait-item");
    const r = el("span", "ny-reason", q.reason === "awaiting-approval" ? "awaiting approval" : String(q.reason || "").replace(/-/g, " "));
    li.append(r, el("span", "", " " + (q.text || "")));
    if (q.session) {
      const b = el("button", "link", `session ${q.short || String(q.session).slice(0, 8)}`);
      b.type = "button";
      b.onclick = () => { toggle(false); if (MK.switchSession) MK.switchSession(q.session); };
      li.append(document.createTextNode(" · "), b);
    }
    const d = q.detail || {};
    if (d.command) li.append(el("code", "ny-cmd", d.command), copyBtn("Copy", d.command));
    else if (d.gate) li.append(el("span", "small mono", ` ${d.gate}: ${d.decision} ${d.subject || ""}`));
    return li;
  }

  function paint() {
    const bar = $("waiting");
    if (!bar) return;
    const extra = needsOnly();
    const n = A.pending.length + extra.length;
    const shown = A.pending.concat([...A.decided.values()].filter((c) => !A.pending.some((p) => p.proposal_id === c.proposal_id)).slice(-3));
    // an open bar stays up while a card it holds shows its outcome; it hides once it is closed
    bar.hidden = n === 0 && !(W.open && shown.length);
    $("wait-n").textContent = n ? String(n) : "";
    const top = A.pending[0] || null;
    const q = top ? null : extra[0];
    $("wait-top").textContent = top ? `${top.tool || "a durable write"} — ${top.summary || top.proposal_id}`
      : q ? q.text || q.reason : "";
    const cmd = top ? top.command : q && q.detail ? q.detail.command : "";
    $("wait-cmd").hidden = !cmd;
    $("wait-cmd").textContent = cmd || "";
    const cp = $("wait-copy");
    cp.hidden = !cmd;
    cp.onclick = () => {
      const done = () => { cp.textContent = "Copied"; setTimeout(() => { cp.textContent = "Copy"; }, 1800); };
      if (navigator.clipboard) navigator.clipboard.writeText(cmd).then(done, () => { cp.textContent = cmd; });
    };
    // the cards (a card mid-decision — a code asked for or being typed — is kept as it is)
    const host = $("approvals-bar");
    const keep = new Map([...host.querySelectorAll(".ap-card")].map((x) => [x.dataset.pid, x]));
    // keyboard focus inside a card this repaint replaces goes to the same control on its
    // replacement (or the card's first control) — never to <body>
    const act = document.activeElement;
    const fCard = act && act.closest ? act.closest(".ap-card") : null;
    const focusAt = fCard && host.contains(fCard) ? { pid: fCard.dataset.pid, label: act.textContent, el: act } : null;
    host.replaceChildren();
    for (const c of shown) {
      const old = keep.get(c.proposal_id);
      if (old && old.busy && old.busy()) { host.append(old); continue; }
      host.append(approvalCard(c, old && old.note ? { note: old.note() } : undefined));
    }
    const ul = $("wait-other");
    ul.replaceChildren(...extra.map(needsItem));
    if (focusAt && !host.contains(document.activeElement)) {
      const card = [...host.querySelectorAll(".ap-card")].find((x) => x.dataset.pid === focusAt.pid);
      const ctl = card ? [...card.querySelectorAll("button, input")] : [];
      const to = ctl.includes(focusAt.el) ? focusAt.el : ctl.find((x) => x.textContent === focusAt.label) || ctl[0];
      if (to) to.focus();   // a busy card is re-attached as the SAME input: the browser keeps its caret
      else if (!bar.hidden) $("wait-toggle").focus();     // its card went (decided elsewhere)
      else { const tab = document.querySelector('#screen-tabs [aria-selected="true"]'); if (tab) tab.focus(); }
    }
    if (!n && !shown.length && W.open) toggle(false);
  }

  function toggle(open) {
    W.open = open === undefined ? !W.open : !!open;
    $("wait-list").hidden = !W.open;
    const t = $("wait-toggle");
    t.setAttribute("aria-expanded", String(W.open));
    t.textContent = W.open ? "Hide" : "Show";
    const bar = $("waiting");
    const inBar = !!document.activeElement && bar.contains(document.activeElement);
    if (!W.open && inBar) t.focus();
    // Closing can be what ends the bar: a decided card kept it up only while open. Repaint, so a
    // bar with nothing waiting goes instead of staying as an empty "Show" (round 2, M1).
    if (!W.open) paint();
    // …and focus never falls to <body> with it: the screen's selected tab takes it.
    if (inBar && bar.hidden) { const tab = document.querySelector('#screen-tabs [aria-selected="true"]'); if (tab) tab.focus(); }
  }

  MK.waiting = {
    setNeeds: (list) => { W.needs = Array.isArray(list) ? list : []; paint(); },
    toggle, count: () => A.pending.length + needsOnly().length,
  };

  async function reload() {
    const seq = ++A.seq;
    const d = await MK.api("/api/approvals").catch(() => null);
    if (seq !== A.seq || !d || d.error) return;
    A.tty = d.approve_here || A.tty;
    A.pending = d.pending || [];
    paint();
  }
  MK.reloadApprovals = reload;

  // live: the server's watcher publishes `approval` when a proposal record changes (a terminal
  // approve, a reject, a redemption, a new proposal) — no polling.
  (MK.liveHooks = MK.liveHooks || []).push((es) => {
    es.addEventListener("open", () => reload());       // (re)connected: catch up on what changed
    es.addEventListener("bus", (ev) => {
      let e; try { e = JSON.parse(ev.data); } catch (_e) { return; }
      if (e && e.kind === "approval") reload();
    });
  });

  MK.wireApprovals = function wireApprovals() {
    $("wait-toggle").onclick = () => toggle();
    reload();
  };

  window.mokataIDE.register({
    id: "approvals",
    commands: [{ id: "approvals.open", title: "Approvals: what is waiting on you",
                 run: () => { reload().then(() => { if (MK.waiting.count()) { toggle(true); $("wait-toggle").focus(); } }); } }],
  });
})();
