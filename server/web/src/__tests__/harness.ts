// Shared L1 harness: a fresh document, the mock keyconnect-api behind fetch, then boot the router at `path`.
import { browser } from "../api/client.js";
import { installFetchMock } from "../api/mock.js";
import { boot, state } from "../app.js";

export async function open(path: string, overrides: Record<string, unknown> = {}) {
  document.body.innerHTML = '<div id="app"></div><div id="overlay-root"></div><div id="toast-root"></div>';
  const mock = installFetchMock(overrides);
  browser.leaving = false; // a fresh page load
  Object.assign(state, { me: null, ui: {}, range: "24h", toasts: [], overlay: null, nav: "closed" });
  history.replaceState(null, "", path);
  await boot();
  return mock;
}

/** Lets pending promise chains (click handlers that await the API) finish. */
export const settle = () => new Promise((r) => setTimeout(r, 0));
export const text = () => document.body.textContent ?? "";
export const click = async (el: Element | null) => { (el as HTMLElement).click(); await settle(); await settle(); };
export const byText = (sel: string, t: string | RegExp) =>
  [...document.querySelectorAll(sel)].find((e) => (typeof t === "string" ? e.textContent?.trim() === t : t.test(e.textContent ?? ""))) ?? null;
