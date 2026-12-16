// @ts-check
/**
 * Shared UI shell helpers: theme toggle (data-kb-theme-toggle), print trigger
 * (data-kb-print), safe DOM construction, toast notifications, and storage.
 */

export const LS_THEME_KEY = "kanban_board_theme_v1";

/** @type {ReturnType<typeof setTimeout> | undefined} */
let toastTimer;

/**
 * Safely read a value from localStorage.
 * @param {string} key
 * @returns {string | null}
 */
export function safeStorageGet(key) {
  try {
    return window.localStorage.getItem(key);
  } catch (err) {
    console.debug("localStorage get unavailable:", err);
    return null;
  }
}

/**
 * Safely write a value to localStorage.
 * @param {string} key
 * @param {string} value
 * @returns {void}
 */
export function safeStorageSet(key, value) {
  try {
    window.localStorage.setItem(key, value);
  } catch (err) {
    console.debug("localStorage set unavailable:", err);
  }
}

/**
 * Apply persisted theme preference to the document root.
 * @returns {void}
 */
export function applySavedTheme() {
  if (safeStorageGet(LS_THEME_KEY) === "light") {
    document.documentElement.setAttribute("data-theme", "light");
  }
}

/**
 * Toggle between dark and light themes and persist the choice.
 * @returns {string}
 */
export function toggleTheme() {
  const isLight = document.documentElement.getAttribute("data-theme") === "light";
  if (isLight) {
    document.documentElement.removeAttribute("data-theme");
    safeStorageSet(LS_THEME_KEY, "dark");
    return "dark";
  }
  document.documentElement.setAttribute("data-theme", "light");
  safeStorageSet(LS_THEME_KEY, "light");
  return "light";
}

/**
 * Initialize shared cross-view behaviors (theme toggles, print buttons,
 * and delegated data-action handlers).
 * @param {Record<string, (target: HTMLElement, event: MouseEvent) => void>} [actions]
 * @returns {void}
 */
export function initSharedShell(actions = {}) {
  applySavedTheme();
  document.addEventListener("click", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;

    if (target.closest("[data-kb-theme-toggle]")) {
      toggleTheme();
      return;
    }
    if (target.closest("[data-kb-print]")) {
      window.print();
      return;
    }

    const actionEl = target.closest("[data-action]");
    if (!(actionEl instanceof HTMLElement)) return;
    const actionName = actionEl.dataset.action || "";
    const handler = actions[actionName];
    if (handler) {
      handler(actionEl, event);
    }
  });
}

/**
 * Display a transient status toast message.
 * @param {string} msg
 * @returns {void}
 */
export function showToast(msg) {
  const toastEl = document.getElementById("toast");
  if (!toastEl) return;
  toastEl.textContent = msg;
  toastEl.classList.add("show");
  if (toastTimer !== undefined) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.remove("show"), 2200);
}

/**
 * Remove all child nodes from a container without using innerHTML.
 * @param {Node} node
 * @returns {void}
 */
export function clearChildren(node) {
  while (node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

/**
 * Create a DOM element safely using properties, dataset, and child nodes.
 * @template {keyof HTMLElementTagNameMap} K
 * @param {K} tag
 * @param {{
 *   className?: string,
 *   text?: string,
 *   attrs?: Record<string, string | boolean | null | undefined>,
 *   dataset?: Record<string, string>,
 *   props?: Record<string, unknown>,
 *   cssVars?: Record<string, string>,
 * }} [opts]
 * @param {...(Node | string | null | undefined | false)} children
 * @returns {HTMLElementTagNameMap[K]}
 */
export function el(tag, opts = {}, ...children) {
  const node = document.createElement(tag);
  if (opts.className) node.className = opts.className;
  if (opts.text !== undefined) node.textContent = opts.text;
  if (opts.attrs) {
    for (const [key, val] of Object.entries(opts.attrs)) {
      if (val === false || val === null || val === undefined) continue;
      if (val === true) node.setAttribute(key, "");
      else node.setAttribute(key, String(val));
    }
  }
  if (opts.dataset) {
    for (const [key, val] of Object.entries(opts.dataset)) {
      node.dataset[key] = val;
    }
  }
  if (opts.props) {
    for (const [key, val] of Object.entries(opts.props)) {
      /** @type {Record<string, unknown>} */ (/** @type {unknown} */ (node))[key] = val;
    }
  }
  if (opts.cssVars) {
    for (const [key, val] of Object.entries(opts.cssVars)) {
      node.style.setProperty(key, val);
    }
  }
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    if (typeof child === "string") {
      node.appendChild(document.createTextNode(child));
    } else {
      node.appendChild(child);
    }
  }
  return node;
}

/**
 * Look up an element by ID with an explicit runtime guard.
 * @param {string} id
 * @returns {HTMLElement | null}
 */
export function byId(id) {
  return document.getElementById(id);
}
