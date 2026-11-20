// L1: live pages refresh themselves every 60 s while visible, quietly (spec web-frontend "Pages refresh on their
// own"; test-plan F4301-F4304, X4301). Fake timers drive the schedule; fetch is wrapped to change the numbers.
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { open, text } from "./harness";

let hidden = false;
Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
const setHidden = (h: boolean) => { hidden = h; document.dispatchEvent(new Event("visibilitychange")); };

beforeEach(() => {
  hidden = false;
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
  vi.setSystemTime(new Date(2027, 0, 1, 12, 4, 0));
});
afterEach(() => { vi.useRealTimers(); });

const tick = (ms: number) => vi.advanceTimersByTimeAsync(ms);
const kpiCalls = (mock: { state: { calls: string[] } }, tab = "overview") => mock.state.calls.filter((c) => c.startsWith(`GET /api/web/kpi/${tab}?`)).length;

/** Wraps the mock fetch: `patchBody` edits KPI bodies, `fail` makes KPI calls answer 500. */
function serve() {
  const ctl = { fail: false, patchBody: (b: Record<string, unknown>) => b };
  const real = globalThis.fetch;
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    if (!String(url).includes("/api/web/kpi/")) return real(url, init);
    const r = await real(url, init); // the mock records the call
    if (ctl.fail) return new Response(JSON.stringify({ error: { type: "internal", message: "boom" } }), { status: 500 });
    return new Response(JSON.stringify(ctl.patchBody(await r.json())), { status: r.status });
  }) as typeof fetch;
  return ctl;
}
const requestsValue = () => [...document.querySelectorAll(".stat")].find((s) => s.textContent?.includes("Requests"))?.querySelector(".stat-value");

test("F4301 every 60 s while visible: same nodes, new numbers, no skeleton, Updated time", async () => {
  const mock = await open("/metrics");
  const ctl = serve();
  const main = document.getElementById("main"), value = requestsValue(), refreshBtn = document.querySelector('[data-action="refresh"]');
  expect(value?.textContent).toBe("1,906");
  expect(document.querySelector("[data-kc-updated]")?.textContent).toBe("Updated 12:04");
  ctl.patchBody = (b) => ({ ...b, requests: 2000 });
  await tick(59_999);
  expect(kpiCalls(mock)).toBe(1);
  await tick(1);
  expect(kpiCalls(mock)).toBe(2);
  expect(document.querySelector(".skeleton")).toBeNull();
  expect(document.getElementById("main")).toBe(main); // patched, not re-rendered
  expect(requestsValue()).toBe(value);
  expect(value?.textContent).toBe("2,000");
  expect(document.querySelector('[data-action="refresh"]')).toBe(refreshBtn);
  expect(document.querySelector("[data-kc-updated]")?.textContent).toBe("Updated 12:05");
  await tick(60_000);
  expect(kpiCalls(mock)).toBe(3);
});

test("F4302 table rows are patched in place and focus stays on the Refresh button", async () => {
  const mock = await open("/metrics/cost");
  const ctl = serve();
  const row = document.querySelector("tbody tr");
  const btn = document.querySelector<HTMLElement>('[data-action="refresh"]');
  btn?.focus();
  ctl.patchBody = (b) => ({ ...b, models: (b.models as Array<Record<string, unknown>>).map((m, i) => (i ? m : { ...m, requests: 4242 })) });
  await tick(60_000);
  expect(kpiCalls(mock, "cost")).toBe(2);
  expect(document.querySelector("tbody tr")).toBe(row);
  expect(row?.textContent).toContain("4,242");
  expect(document.activeElement).toBe(btn);
});

test("F4303 hidden tab pauses; shown again refreshes at once when due, else at the 60 s mark", async () => {
  const mock = await open("/metrics");
  setHidden(true);
  await tick(5 * 60_000);
  expect(kpiCalls(mock)).toBe(1);
  setHidden(false);
  await tick(0);
  expect(kpiCalls(mock)).toBe(2); // stale: at once
  setHidden(true);
  await tick(10_000);
  setHidden(false);
  await tick(0);
  expect(kpiCalls(mock)).toBe(2); // 10 s old: not yet
  await tick(50_000);
  expect(kpiCalls(mock)).toBe(3);
});

test("F4304 no refresh while a dialog is open or a field has focus; it runs right after", async () => {
  const mock = await open("/metrics");
  (document.querySelector('[data-action="devices"]') as HTMLElement).click();
  await tick(0);
  await tick(3 * 60_000);
  expect(kpiCalls(mock)).toBe(1);
  document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
  await tick(5_000);
  expect(kpiCalls(mock)).toBe(2);

  const input = document.createElement("input"); // stands in for any field the user is typing in
  document.getElementById("main")?.appendChild(input);
  input.focus();
  await tick(3 * 60_000);
  expect(kpiCalls(mock)).toBe(2);
  input.blur();
  await tick(5_000);
  expect(kpiCalls(mock)).toBe(3);
});

test("F4304 API access: no refresh while the New key form is open", async () => {
  const mock = await open("/api-access");
  const keys = () => mock.state.calls.filter((c) => c === "GET /api/web/keys").length;
  (document.querySelector('[data-action="api-new-key"]') as HTMLElement).click();
  await tick(0);
  await tick(2 * 60_000);
  expect(keys()).toBe(1);
  document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
  await tick(5_000);
  expect(keys()).toBe(2);
  expect(document.querySelector("[data-kc-updated]")?.textContent).toMatch(/^Updated \d\d:\d\d$/);
});

test("X4301 failures back off (2, 4 min ...) with one inline note, data kept, no toast; success resets", async () => {
  const mock = await open("/metrics");
  const ctl = serve();
  ctl.fail = true;
  await tick(60_000);
  expect(kpiCalls(mock)).toBe(2);
  expect(text()).toContain("Couldn't refresh.");
  expect(document.querySelectorAll("[data-kc-updated] [role=status]")).toHaveLength(1);
  expect(text()).toContain("1,906"); // the last data stays
  expect(document.getElementById("toast-root")?.textContent).toBe("");
  await tick(119_999);
  expect(kpiCalls(mock)).toBe(2);
  await tick(1);
  expect(kpiCalls(mock)).toBe(3); // 2 min later
  await tick(239_999);
  expect(kpiCalls(mock)).toBe(3);
  await tick(1);
  expect(kpiCalls(mock)).toBe(4); // 4 min later
  expect(document.querySelectorAll("[data-kc-updated] [role=status]")).toHaveLength(1);
  ctl.fail = false;
  await tick(480_000);
  expect(kpiCalls(mock)).toBe(5);
  expect(text()).not.toContain("Couldn't refresh");
  await tick(60_000);
  expect(kpiCalls(mock)).toBe(6); // back to 60 s
});

test("Refresh button refreshes quietly once the page has data; the Desktop app page never refreshes itself", async () => {
  const mock = await open("/metrics");
  const main = document.getElementById("main");
  (document.querySelector('[data-action="refresh"]') as HTMLElement).click();
  expect(document.querySelector(".skeleton")).toBeNull();
  await tick(0);
  expect(kpiCalls(mock)).toBe(2);
  expect(document.getElementById("main")).toBe(main);

  const dl = await open("/download");
  await tick(5 * 60_000);
  expect(dl.state.calls.filter((c) => c.startsWith("GET /api/web/downloads")).length).toBe(1);
});
