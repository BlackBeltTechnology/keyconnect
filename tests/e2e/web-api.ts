// Web client L3 support: UI behaviour on fixed data. Pages, assets and sign-in come from the real stack;
// `mockApi` answers every other `/api/web/*` call from the shared mock (server/web/src/api/mock.js, the same
// fixtures vitest uses), so these tests need no session. Tests about the real session (sign-in gate, sign-out)
// use `signedIn` / `signInAs` from fixtures.ts and no `mockApi`.
// - Page paths: a 404 document would be replaced by the web client's index.html (keyconnect-api serves it now).
import type { Page, Route } from "@playwright/test";
import { createMock } from "../../server/web/src/api/mock.js";

const ORIGIN = new URL(process.env.KC_BASE_URL ?? "http://localhost:8480").origin;
const CSP = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'";
export type Overrides = Record<string, unknown>;
export const PAGES = ["/metrics", "/metrics/cost", "/metrics/performance", "/metrics/reliability", "/metrics/accounts", "/metrics/people", "/api-access", "/download"];

export async function mockApi(page: Page, overrides: Overrides = {}) {
  const mock = createMock(overrides);
  // Errors after the page closed (an aborted or late request at test end) are not test failures.
  await page.route("**/*", (route) => handle(route).catch((e) => { if (!page.isClosed() && !/Test ended|closed/.test(String(e))) throw e; }));
  async function handle(route: Route) {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== ORIGIN) return route.fallback();
    const isApi = url.pathname.startsWith("/api/web/") && !/^\/api\/web\/auth\/(login|callback|gate\/)/.test(url.pathname);
    if (isApi) {
      const { status, body } = await mock.handle(req.method(), url.pathname + url.search, req.postData() ? JSON.parse(req.postData()!) : undefined);
      return route.fulfill({ status, contentType: "application/json", body: status === 204 ? "" : JSON.stringify(body) });
    }
    if (req.resourceType() === "document" && !/^\/(api|auth|downloads|updates)\//.test(url.pathname)) {
      let res = await route.fetch();
      if (res.status() === 404) res = await route.fetch({ url: `${url.origin}/` });
      // the web-security CSP (until keyconnect-api sends it): no inline script, no inline style
      return route.fulfill({ response: res, headers: { ...res.headers(), "content-security-policy": CSP } });
    }
    return route.fallback();
  }
  return mock;
}
