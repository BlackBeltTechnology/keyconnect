// Tiny app kit for the mocks: one render function, event delegation by data-action, overlays, toasts, theme.
import { toString, html } from "./lib/html.js";
import { applyStyles } from "./lib/dom.js";
import { morphChildren } from "./lib/morph.js";
import { icon, button } from "./components/ui.js";

let view = () => "";
let overlay = null;
let shown = null; // the overlay now in the page
const handlers = {};

export function mount(fn, actions) {
  view = fn;
  Object.assign(handlers, actions);
  document.addEventListener("click", (e) => {
    let el = e.target.closest("[data-action]");
    // Clickable rows: a click anywhere in a row (outside its own buttons, links and fields) runs the row's main
    // button, so the whole row opens the item while the name stays the keyboard and screen-reader target.
    if (!el) { const row = e.target.closest("tr.row-link"); if (row && !e.target.closest("a, button, input, select, label, textarea")) el = row.querySelector("[data-row-main]"); }
    if (!el) return;
    const fnName = el.dataset.action;
    if (fnName === "close-overlay") { closeOverlay(); return; }
    if (handlers[fnName]) { e.preventDefault(); handlers[fnName](el, e); }
  });
  document.addEventListener("change", (e) => {
    const el = e.target.closest("[data-change]");
    if (el && handlers[el.dataset.change]) handlers[el.dataset.change](el, e);
  });
  document.addEventListener("input", (e) => {
    const el = e.target.closest("[data-input]");
    if (el && handlers[el.dataset.input]) handlers[el.dataset.input](el, e);
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && overlay) closeOverlay(); });
  render();
}

// The Unsaved changes bar's height (page or drawer): while it shows, focus and scrolling keep content clear of it
// (scroll-padding in mock.css).
const savebarSpace = () => document.documentElement.style.setProperty("--savebar-h", `${document.querySelector(".savebar")?.offsetHeight ?? 0}px`);

const focusKey = (el) => el ? `${el.id}|${el.dataset.action || el.dataset.change || ""}|${el.dataset.id || ""}|${el.dataset.g || ""}|${el.dataset.role || ""}` : "";

/** Updates `root` in place to the new markup: unchanged nodes stay, so nothing flashes and scroll is kept. */
function patch(root, markup) {
  const focused = root.contains(document.activeElement) ? document.activeElement : null;
  const key = focusKey(focused);
  const tpl = document.createElement("template");
  tpl.innerHTML = toString(markup);
  morphChildren(root, tpl.content);
  // Fields show the rendered state, not what was typed or clicked since the last render.
  root.querySelectorAll("input").forEach((el) => {
    const value = el.getAttribute("value") ?? (/^(checkbox|radio)$/.test(el.type) ? "on" : "");
    if (el.value !== value) el.value = value;
    el.checked = el.hasAttribute("checked");
  });
  root.querySelectorAll("select").forEach((el) => { el.selectedIndex = Math.max(0, [...el.options].findIndex((o) => o.hasAttribute("selected"))); });
  applyStyles(root);
  // Nodes are matched by position: never leave the focus on a node that has become another control.
  if (focused && focusKey(focused) !== key) focused.blur();
}

/** The field in use never sits under the floating Unsaved changes bar. */
function clearOfSavebar(el) {
  const bar = document.querySelector(".savebar");
  if (bar && el.getBoundingClientRect().bottom > bar.getBoundingClientRect().top) el.scrollIntoView({ block: "center" });
}

export function render() {
  const app = document.getElementById("app");
  const focusId = document.activeElement?.id;
  patch(app, view());
  const root = document.getElementById("overlay-root");
  if (overlay && overlay === shown) patch(root, overlay());
  else { root.innerHTML = overlay ? toString(overlay()) : ""; applyStyles(root); }
  shown = overlay;
  savebarSpace();
  const field = focusId && document.getElementById(focusId);
  if (field) { field.focus(); clearOfSavebar(field); }
}

/** Re-render the open overlay in place: no open animation, scroll and focus kept (edits inside a drawer). */
export function refreshOverlay(fn) {
  const root = document.getElementById("overlay-root");
  const top = root.querySelector(".drawer-body, .modal-body")?.scrollTop || 0;
  const key = root.contains(document.activeElement) ? focusKey(document.activeElement) : "";
  const caret = key ? [document.activeElement.selectionStart, document.activeElement.selectionEnd] : []; // typing keeps its place
  overlay = shown = fn; root.classList.add("no-anim"); patch(root, overlay());
  const body = root.querySelector(".drawer-body, .modal-body"); if (body) body.scrollTop = top;
  savebarSpace();
  const to = key && ([...root.querySelectorAll("button, select, input")].find((e) => focusKey(e) === key) || root.querySelector("[role=dialog]"));
  to?.focus();
  if (to) clearOfSavebar(to);
  if (to && caret[0] != null && to.setSelectionRange) to.setSelectionRange(caret[0], caret[1]);
}

export function openOverlay(fn) { document.getElementById("overlay-root")?.classList.remove("no-anim"); overlay = fn; render(); document.querySelector("#overlay-root [role=dialog] button, #overlay-root [role=dialog] input")?.focus(); }
export function closeOverlay() { overlay = null; render(); }

export function toast(text, tone = "ok") {
  const root = document.getElementById("toast-root");
  const el = document.createElement("div");
  el.className = "toast";
  el.innerHTML = toString(html`${icon(tone === "ok" ? "circle-check" : "info-circle")}<div class="grow">${text}</div>`);
  root.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

const THEMES = ["dark", "light", "contrast"];
const THEME_NAME = { dark: "Dark", light: "Light", contrast: "High contrast" };
export function themeButton() {
  const cur = document.documentElement.dataset.theme || "dark";
  const next = THEMES[(THEMES.indexOf(cur) + 1) % THEMES.length];
  return button({ icon: { dark: "moon", light: "sun", contrast: "palette" }[cur], variant: "ghost", title: `Theme: ${THEME_NAME[cur]}. Switch to ${THEME_NAME[next].toLowerCase()}`, action: "cycle-theme" });
}
export function cycleTheme() {
  const cur = document.documentElement.dataset.theme || "dark";
  document.documentElement.dataset.theme = THEMES[(THEMES.indexOf(cur) + 1) % THEMES.length];
  render();
}
