// mokata ide — the last step of pairing (0.0.30 F1). `POST /pair` answered with this window's API
// secret in a <meta>: keep it in localStorage (its origin includes the PORT, so another 127.0.0.1
// server never sees it), then REPLACE this history entry with the review window — so Back never
// returns to a page holding the secret. The sid cookie is HttpOnly; the secret alone opens nothing.
"use strict";

(function () {
  const meta = (name) => {
    const m = document.querySelector('meta[name="' + name + '"]');
    return m ? m.getAttribute("content") || "" : "";
  };
  const secret = meta("mokata-session");
  const target = meta("mokata-target") || "/";
  try { window.localStorage.setItem("mokata-ide:session", secret); } catch (_e) { /* no storage: the page says "not paired" */ }
  // the window this replaces us with LANDS with focus on its first landmark, not on <body> (0.0.30 F1
  // row 11): a one-shot note for the next load of this tab, read and cleared by the window itself
  try { window.sessionStorage.setItem("mokata-ide:landed", "1"); } catch (_e) { /* no storage: it lands on <body> */ }
  // only a same-origin path is followed (the server writes it; this is belt and braces)
  window.location.replace(target.charAt(0) === "/" && target.charAt(1) !== "/" ? target : "/");
})();
