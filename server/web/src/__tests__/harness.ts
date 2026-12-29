// Shared L1 harness: a fresh document, the mock keyconnect-api behind fetch, then boot the router at `path`.
import { browser } from "../api/client.js";
import { installFetchMock } from "../api/mock.js";
import { boot, state } from "../app.js";
import { placeMetrics } from "../lib/metrics-island.js";
import { placeTables } from "../lib/tables.js";

export async function open(path: string, overrides: Record<string, unknown> = {}) {
  document.getElementById("app")?.replaceChildren();
  placeTables(); placeMetrics({}); // a fresh page load: the React parts of the last one (sort, filters, open popups) are gone
  document.body.innerHTML = '<div id="app"></div><div id="overlay-root"></div><div id="toast-root"></div>';
  const mock = installFetchMock(overrides);
  browser.leaving = false; // a fresh page load
  Object.assign(state, { me: null, ui: {}, range: "24h", toasts: [], overlay: null, nav: "closed" });
  history.replaceState(null, "", path);
  await boot();
  await drawn(mock);
  return mock;
}

const later = setTimeout; // the real one: still ticks under fake timers
/** Waits (real time) until `ready`; gives up quietly, so the assertion that follows says what is missing. */
export async function until(ready: () => boolean, tries = 500) {
  for (let i = 0; i < tries && !ready(); i++) await new Promise((r) => later(r, 2));
}

/** The React parts load after the page is drawn: the sortable tables, and Usage with its own numbers. */
export async function drawn(mock?: { state: { calls: string[] } }) {
  await until(() => [...document.querySelectorAll('[data-island^="table:"]')].every((s) => s.firstElementChild?.classList.contains("island")));
  const usage = () => document.querySelector('[data-island="usage"]');
  if (usage()) await until(() => (!mock || mock.state.calls.some((c) => c.startsWith("GET /api/web/kpi/usage?"))) && !!usage()?.querySelector('table [role="checkbox"]'));
  await until(() => [...document.querySelectorAll('[data-island="performance"]')].every((s) => !!s.querySelector(".panel")));
  await until(() => [...document.querySelectorAll('[data-island="filters"]')].every((s) => !!s.querySelector('[data-slot="multi-select"]')));
}

/** Lets pending promise chains (click handlers that await the API) finish. */
export const settle = () => new Promise((r) => setTimeout(r, 0));
export const text = () => document.body.textContent ?? "";
export const click = async (el: Element | null) => { (el as HTMLElement).click(); await settle(); await settle(); await drawn(); };

/** Table headings: the sort button, the funnel, its popup, and typing into a React input. */
export const header = (label: string) => [...document.querySelectorAll("th")].find((th) => th.textContent?.trim() === label) as HTMLElement;
export const sortBy = (label: string) => click(header(label).querySelector("button:not([aria-label])"));
export const openFilter = (label: string) => click(document.querySelector(`button[aria-label="Filter by ${label}"]`));
export const filterPopup = () => document.querySelector('[data-slot="table-filter"]') as HTMLElement;
export async function typeInto(label: string, value: string) {
  const input = document.querySelector(`input[aria-label="${label}"]`) as HTMLInputElement;
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
  await settle(); await settle();
}
/** The first column's text of every row, without the avatar. */
export const names = () => [...document.querySelectorAll("tbody tr td:first-child")].map((td) => (td.querySelector(".cell-main > span") ?? td).textContent?.trim());
/** Real `fetch` behaviour the mock lacks: a slow answer (`ms` for URLs holding `match`) that an abort cancels. */
export function slowFetch(match: string, ms: number) {
  const real = globalThis.fetch;
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    if (String(url).includes(match)) await new Promise((r) => later(r, ms));
    if (init?.signal?.aborted) throw new DOMException("aborted", "AbortError");
    return real(url, init);
  }) as typeof fetch;
}
export const byText = (sel: string, t: string | RegExp) =>
  [...document.querySelectorAll(sel)].find((e) => (typeof t === "string" ? e.textContent?.trim() === t : t.test(e.textContent ?? ""))) ?? null;
