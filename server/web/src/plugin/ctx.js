// Plugin page state and the write helper shared by the page modules (no imports back into app.js).
import * as store from "./store.js";
import { GROUPS, PROVIDERS } from "./store.js";

export const S = {
  tab: "groups", provClosed: null, ready: false, loadError: "",
  auth: { state: window.parent === window ? "standalone" : "waiting" },
  pool: { group: "all", provider: "all", status: "all" },
  grp: { sel: null, draft: null },
  audit: { group: "all", source: "all", q: "", when: "all", outcome: "all" },
  first: null,
};

export const message = (e) => (e?.message || "Something went wrong").replace(/([^.?!])$/, "$1.");

/** Reload the data, keep the chosen group; a fresh install shows the first-run step. */
export async function reload(tab = null) {
  const failed = await store.load(tab);
  S.loadError = failed.length ? message(failed[0]) : "";
  if (!S.provClosed) S.provClosed = new Set(Object.keys(PROVIDERS));
  if (!GROUPS.some((g) => g.name === S.grp.sel)) { S.grp.sel = GROUPS[0]?.name || null; S.grp.draft = null; }
  if (!GROUPS.length && !S.first) S.first = { name: "", err: "" };
}

/** Run a write, then refresh what it touched (`tab`: one page, null: everything). Errors come back as text, except a
 *  request to sign in again (temporary passwords), which the caller handles. `conflict`: someone else changed it first. */
export async function act(fn, tab = S.tab) {
  try {
    const out = await fn();
    await reload(tab);
    return out;
  } catch (e) {
    if (e.extra?.sign_in_url) return { error: message(e), signIn: e.extra.sign_in_url };
    return { error: message(e), conflict: e.status === 409 };
  }
}
