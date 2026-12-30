// Fake /api/app/* for the bundled desktop view (client/ui): GETs answered from `fx`, writes logged in `fx.writes`;
// shell events pushed with `kcBridge.emit`. Shared by view.spec.ts and model.spec.ts.
import { expect, type Page } from "@playwright/test";

export type Fx = { me: any; accounts: any[]; gifts: any; queue: any; askable: any[]; asks: any; writes: string[]; bodies?: any[]; reads?: string[]; fail?: Record<string, number>; providers?: any[]; get?: Record<string, unknown> };

export async function open(page: Page, fx: Fx, status: Record<string, unknown> = {}) {
  const base = { server: "https://keyconnect.example.com", host: "keyconnect.example.com", footer_text: "Connected · keyconnect.example.com" };
  await page.addInitScript((s) => { (globalThis as any).kcStatus = s; }, { ...base, ...status });
  await page.route("**/api/app/**", async (route) => {
    const req = route.request(); const path = new URL(req.url()).pathname; const m = req.method();
    const json = (body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    const body = JSON.parse(req.postData() || "null");
    if (m !== "GET") { fx.writes.push(`${m} ${path}`); fx.bodies?.push(body); } else fx.reads?.push(path);
    const fail = fx.fail?.[`${m} ${path}`];
    if (fail) return json({ error: { type: "keyconnect_internal", message: "Something went wrong", code: fail } }, fail);
    if (m === "GET") {
      const map: Record<string, unknown> = { "/api/app/me": fx.me, "/api/app/accounts": fx.accounts, "/api/app/gifts": fx.gifts, "/api/app/queue": fx.queue,
        "/api/app/group/accounts": fx.askable, "/api/app/asks": fx.asks, "/api/app/providers": fx.providers ?? [] };
      return json(fx.get?.[path] ?? map[path] ?? {});
    }
    const answer = path.match(/^\/api\/app\/asks\/(.+)\/answer$/);
    if (answer) {
      const a = fx.asks.incoming.find((x: any) => x.ask_id === answer[1]);
      fx.asks.incoming = fx.asks.incoming.filter((x: any) => x !== a);
      return json({ ask: { ...a, status: "yes" }, gift: null });
    }
    if (m === "PUT" && path === "/api/app/queue") { fx.queue = { ...fx.queue, items: body.items }; return json(fx.queue); } // stored like the server
    return json(body);
  });
  await page.goto("/index.html");
  await expect(page.locator(".window")).toBeVisible();
}
export const emit = (page: Page, name: string, payload: unknown = null) => page.evaluate(([n, p]) => (globalThis as any).kcBridge.emit(n, p), [name, payload] as const);
