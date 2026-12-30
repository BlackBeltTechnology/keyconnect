// Where the keyboard goes around a dialog or drawer (all of them, React or not): closing gives the focus back to the control
// that opened it, also when the page was redrawn meanwhile, and never to the page body. `trapTab` keeps Tab inside those of
// components/ui.js and inside the open phone menu (app.js); Base UI does that for the React ones.
const CONTROLS = "a[href], button, input, select, textarea, summary, [tabindex]";
const shown = (el) => !el.disabled && (el.checkVisibility?.({ visibilityProperty: true }) ?? true);
/** The same control after a redraw: its id, address and data attributes, and its label. */
const keyOf = (el) => [el.tagName, el.id, el.getAttribute("href"), JSON.stringify(el.dataset), el.getAttribute("aria-label")].join("|");
const sameAs = (key) => [...document.querySelectorAll(CONTROLS)].find((el) => keyOf(el) === key && shown(el));

let opener = null, openerKey = "";
/** Call before a dialog opens (not when one replaces another). A dialog that follows a closing one keeps its opener. */
export function rememberOpener() {
  const el = document.activeElement;
  if (el?.closest("[role=dialog]")) return;
  opener = el === document.body ? null : el;
  openerKey = opener ? keyOf(opener) : "";
}
/** The control to return to, or the page when it is gone. */
export const openerNow = () => (opener?.isConnected && keyOf(opener) === openerKey && shown(opener) ? opener : (opener && sameAs(openerKey)) || document.getElementById("main"));
export const returnFocus = () => openerNow()?.focus({ preventScroll: true });

/** Runs a redraw that replaces nodes; the focus stays on the same control, or on the page when the control is gone. */
export function keepFocus(root, redraw) {
  const el = document.activeElement, key = el && el !== root && root.contains(el) ? keyOf(el) : "";
  redraw();
  if (key && !el.isConnected) (sameAs(key) || document.getElementById("main"))?.focus({ preventScroll: true });
}

export function trapTab(e, box = document.querySelector("#overlay-root [role=dialog]")) {
  const at = document.activeElement;
  if (e.key !== "Tab" || !box || at.closest("[data-base-ui-portal]")) return; // an open list over the dialog moves on by itself
  const all = [...box.querySelectorAll(CONTROLS)].filter((el) => el.tabIndex >= 0 && shown(el)), end = e.shiftKey ? all[0] : all.at(-1);
  if (box.contains(at) && at !== end && !(e.shiftKey && at === box)) return;
  e.preventDefault();
  (e.shiftKey ? all.at(-1) : all[0])?.focus();
}
