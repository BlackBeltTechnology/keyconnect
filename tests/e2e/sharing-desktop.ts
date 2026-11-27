// WP-sharing L3 support: the bundled desktop view (client/ui) served from disk on a fake origin, with a fake
// `/api/app/*` (no Tauri: bridge.js sends API calls to the page origin, shell events go in via `kcBridge.emit`).
// Same approach as WP-desktop's client/e2e/view.spec.ts, but inside the stack L3 suite.
import { readFileSync } from "node:fs";
import { expect, test, type Page, type TestInfo } from "@playwright/test";

export const DESKTOP = "http://desktop.kc.test";
const UI = new URL("../../client/ui/", import.meta.url);
const TYPES: Record<string, string> = { html: "text/html", js: "text/javascript", css: "text/css", svg: "image/svg+xml", png: "image/png", woff2: "font/woff2", json: "application/json" };

export const person = (name: string) => ({ user_id: `u-${name.split(" ")[0].toLowerCase()}`, name });
export const own = (id: string, label: string, o: Record<string, unknown> = {}) => ({
  id, label, provider: "anthropic", plan: "subscription_window", status: "active", paused_by: null,
  windows: [{ window: "week", used_pct: 20, reset_at: new Date(Date.now() + 3 * 3600e3).toISOString(), known: true }], left_pct: 80,
  sharing_enabled: true, limit_pct: 60, leftovers_enabled: false, limit_min_pct: 10, limit_max_pct: 80, weekly_budget_usd: null, gifts_given: [], ...o,
});
export const giftTo = (name: string, amount: string) => ({ gift_id: `g-${name}`, receiver: person(name), amount, unit: "pct", window_label: "week", ends_at: null });
export const ask = (id: string, name: string, o: Record<string, unknown> = {}) => ({
  ask_id: id, account_id: "a1", account_label: "Claude Max", asker: person(name), owner: person("Ben Miller"), amount: "10", unit: "pct",
  duration: "1w", window_label: "week", message: null, status: "open", created_at: new Date(Date.now() - 600e3).toISOString(), max_give: "50", room_ok: true, ...o,
});

export type Fx = { me: any; accounts: any[]; gifts: any; queue: any; askable: any[]; asks: any; writes: { method: string; path: string; body: any }[];
  put?: (path: string, body: any) => unknown };
export function fixtures(): Fx {
  return {
    me: { user_id: "u-ben", name: "Ben Miller", email: "ben@example.com", group: { id: "g1", name: "platform" }, group_state: "one",
      notifications: { asks: true, answers: true, login_expiry: true, gift_almost_gone: false, running_low: true } },
    accounts: [], gifts: { received: [], given: [] }, queue: { items: [{ kind: "spare" }] }, askable: [], asks: { incoming: [], outgoing: [] }, writes: [],
  };
}

/** Opens the desktop view; GETs answer from `fx` (read at call time), writes are logged and echoed (or `fx.put`). */
export async function openDesktop(page: Page, fx: Fx) {
  await page.addInitScript((s) => { (globalThis as any).kcStatus = s; },
    { server: "https://keyconnect.example.com", host: "keyconnect.example.com", footer_text: "Connected · keyconnect.example.com" });
  await page.route(`${DESKTOP}/**`, async (route) => {
    const req = route.request(); const path = new URL(req.url()).pathname; const m = req.method();
    const json = (body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (!path.startsWith("/api/app/")) {
      const file = path === "/" ? "index.html" : path.slice(1);
      try { return await route.fulfill({ contentType: TYPES[file.split(".").pop()!] ?? "application/octet-stream", body: readFileSync(new URL(file, UI)) }); }
      catch { return route.fulfill({ status: 404, body: "" }); }
    }
    if (m === "GET") {
      const map: Record<string, unknown> = { "/api/app/me": fx.me, "/api/app/accounts": fx.accounts, "/api/app/gifts": fx.gifts, "/api/app/queue": fx.queue,
        "/api/app/group/accounts": fx.askable, "/api/app/asks": fx.asks, "/api/app/providers": [] };
      return json(map[path] ?? {});
    }
    const body = JSON.parse(req.postData() || "null");
    fx.writes.push({ method: m, path, body });
    return json(fx.put ? fx.put(path, body) : body);
  });
  await page.goto(`${DESKTOP}/index.html`);
  await expect(page.locator(".window")).toBeVisible();
}

export const emit = (page: Page, name: string, payload: unknown = null) =>
  page.evaluate(([n, p]) => (globalThis as any).kcBridge.emit(n, p), [name, payload] as const);

/** The desktop view has its own theme tests (client/e2e); these behaviour checks run once. */
export const onlyDark = (info: TestInfo) => test.skip(info.project.name !== "dark", "theme-independent");
