// State of the React part of the plugin (Accounts page, its dialogs, the signed-out notification). The data stays in
// store.js; `bump()` redraws the React part, kit.js `render()` redraws the rest and calls `bump()` too.
import { useSyncExternalStore } from "react";
import { S, act, reload } from "../ctx.js";
import { render } from "../kit.js";
import { ACCOUNTS, GROUPS, person } from "../store.js";

let version = 0;
const listeners = new Set();
const subscribe = (fn) => { listeners.add(fn); return () => listeners.delete(fn); };
export const bump = () => { version++; listeners.forEach((fn) => fn()); };
export const useStore = () => useSyncExternalStore(subscribe, () => version);

/** The one open dialog: { kind, id } (dialogs.jsx) or null. */
export const ui = { open: null };
export const show = (kind, props = {}) => { ui.open = { kind, ...props }; bump(); };
export const close = () => { ui.open = null; bump(); };

/** A write, then fresh accounts everywhere. Returns the answer, or { error }. */
export async function save(fn) {
  const r = await act(fn, "pool");
  render();
  return r;
}

export function goToAccounts(filter) {
  S.tab = "pool";
  if (filter) S.pool = { group: "all", provider: "all", status: "all", ...filter };
  history.replaceState(null, "", `${location.search}#pool`);
  render();
}

/** The accounts again every minute, so a sign-in that ends shows up on an open page. Fields in use are not redrawn. */
export function watchAccounts() {
  setInterval(async () => {
    if (!S.ready || document.hidden) return;
    const before = signedOut().length;
    await reload("pool");
    if (signedOut().length === before) bump(); else render();
  }, 60_000);
}

export const signedOut = () => ACCOUNTS.filter((a) => a.signedOut);
/** A shared sign-in or plan key: no budget, capped by the plan's limit windows. */
export const isPlan = (a) => a.shared && a.plan !== "metered";
/** Whose account: a person, a group account (D24) or a provider shared with all groups (D18, D30). */
export const whose = (a) => (a.shared ? "Shared with all groups" : a.groupAccount ? `Group account · ${a.group}${a.managedBy ? ` · managed by ${a.managedBy}` : ""}` : `${person(a.owner).name} · ${a.group}`);
export const money = (v) => `$${Number.isInteger(+v.toFixed(2)) ? v.toFixed(0) : v.toFixed(2)}`;
export const even = () => (GROUPS.length ? Math.round(10000 / GROUPS.length) / 100 : 0);
