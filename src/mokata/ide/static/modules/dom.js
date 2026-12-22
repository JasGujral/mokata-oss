// @ts-check
// mokata ide — DOM helpers for the ES-module components (0.0.32 H5c, doc 115 §4.1). The first module the server
// serves from static/modules/ (loaded as <script type="module">); every workspace component imports from here.
// SAFETY: text reaches the DOM through textContent only.

/**
 * A new element with a class and text (text through textContent only).
 * @template {keyof HTMLElementTagNameMap} K
 * @param {K} tag @param {string} [cls] @param {string} [text]
 * @returns {HTMLElementTagNameMap[K]}
 */
export function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/**
 * Add a listener and return the function that removes it — what a component's dispose() calls.
 * @param {EventTarget} target @param {string} type @param {EventListenerOrEventListenerObject} fn
 * @param {boolean | AddEventListenerOptions} [opts]
 * @returns {() => void}
 */
export function listen(target, type, fn, opts) {
  target.addEventListener(type, fn, opts);
  return () => target.removeEventListener(type, fn, opts);
}

/**
 * The page's one API door (`MK.api` in app.js: session headers, jobs, errors as answers). A GET with no body, a POST
 * with one. Read here so no component spells `window.MK` itself.
 * @param {string} path @param {unknown} [body]
 * @returns {Promise<any>}
 */
export function api(path, body) {
  const mk = /** @type {{api?: (p: string, b?: unknown) => Promise<any>}} */ (window.MK || {});
  if (!mk.api) return Promise.resolve({ error: "NotReady", note: "the page is still loading" });
  return mk.api(path, body);
}
