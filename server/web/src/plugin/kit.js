// Tiny app kit of the plugin (from the approved mock's kit.js): one render function, event delegation by data-action, overlays, toasts, theme.
import { toString } from "../lib/html.js";
import { applyStyles } from "../lib/dom.js";
import { morphChildren } from "../lib/morph.js";
import { rememberOpener, returnFocus, trapTab } from "../lib/dialog-focus.js";
import { placeTables } from "../lib/tables.js";
import { manager } from "./ui/toast.jsx";

let view = () => "";
let overlay = null;
let shown = null; // the overlay now in the page
const handlers = {};
let drawn = () => {};
/** Called after every render(): the React part (accounts/index.jsx) redraws with the rest. */
export const onRender = (fn) => { drawn = fn; };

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
  document.addEventListener("keydown", (e) => { if (!overlay) return; if (e.key === "Escape") closeOverlay(); else trapTab(e); });
  render();
}

const focusKey = (el) => el ? `${el.id}|${el.dataset.action || el.dataset.change || ""}|${el.dataset.id || ""}|${el.dataset.g || ""}|${el.dataset.role || ""}` : "";

const islands = {};
/** The node React draws into (accounts/index.jsx). It outlives the pages: `placeIslands` puts it into the element
 *  marked `data-island="<name>"` whenever the page has one; morph.js leaves those elements' content alone. */
export const island = (name) => (islands[name] ??= Object.assign(document.createElement("div"), { className: "island" }));
const placeIslands = (root) => root.querySelectorAll('[data-island]:not([data-island^="table:"])').forEach((slot) => { const node = island(slot.dataset.island); if (node.parentNode !== slot) slot.replaceChildren(node); });

/** Updates `root` in place to the new markup: unchanged nodes stay, so nothing flashes and scroll is kept. */
function patch(root, markup) {
  const focused = root.contains(document.activeElement) ? document.activeElement : null;
  const key = focusKey(focused);
  const tpl = document.createElement("template");
  tpl.innerHTML = toString(markup);
  morphChildren(root, tpl.content);
  // Fields show the rendered state, not what was typed or clicked since the last render.
  root.querySelectorAll("input:not([data-island] *)").forEach((el) => {
    const value = el.getAttribute("value") ?? (/^(checkbox|radio)$/.test(el.type) ? "on" : "");
    if (el.value !== value) el.value = value;
    el.checked = el.hasAttribute("checked");
  });
  root.querySelectorAll("select:not([data-island] *)").forEach((el) => { el.selectedIndex = Math.max(0, [...el.options].findIndex((o) => o.hasAttribute("selected"))); });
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
  const app = document.getElementById("main");
  const focusId = document.activeElement?.id;
  patch(app, view());
  placeIslands(app);
  const root = document.getElementById("overlay-root");
  if (overlay && overlay === shown) patch(root, overlay());
  else { root.innerHTML = overlay ? toString(overlay()) : ""; applyStyles(root); }
  shown = overlay;
  placeTables();
  // The Unsaved changes bar's height: while it shows, focus and scrolling keep content clear of it (scroll-padding).
  document.documentElement.style.setProperty("--savebar-h", `${app.querySelector(".savebar")?.offsetHeight ?? 0}px`);
  const field = focusId && document.getElementById(focusId);
  if (field) { field.focus(); clearOfSavebar(field); }
  if (overlay && document.activeElement === document.body) root.querySelector("[role=dialog]")?.focus(); // the control in use was redrawn
  drawn();
}

/** Re-render the open overlay in place: no open animation, scroll and focus kept (edits inside a drawer). */
export function refreshOverlay(fn) {
  const root = document.getElementById("overlay-root");
  const top = root.querySelector(".drawer-body, .modal-body")?.scrollTop || 0;
  const key = root.contains(document.activeElement) ? focusKey(document.activeElement) : "";
  overlay = shown = fn; root.classList.add("no-anim"); patch(root, overlay()); placeTables();
  const body = root.querySelector(".drawer-body, .modal-body"); if (body) body.scrollTop = top;
  const to = key && ([...root.querySelectorAll("button, select, input")].find((e) => focusKey(e) === key) || root.querySelector("[role=dialog]"));
  if (to) { to.focus(); clearOfSavebar(to); }
}

export function openOverlay(fn) { if (!overlay) rememberOpener(); document.getElementById("overlay-root")?.classList.remove("no-anim"); overlay = fn; render(); document.querySelector("#overlay-root [role=dialog] button, #overlay-root [role=dialog] input")?.focus(); }
export function closeOverlay() { const was = overlay; overlay = null; render(); if (was) returnFocus(); }

/** A short message at the bottom right (ui/toast.jsx). */
export const toast = (title, tone = "ok") => { manager.add({ title, type: tone === "ok" ? "success" : "warning" }); };
