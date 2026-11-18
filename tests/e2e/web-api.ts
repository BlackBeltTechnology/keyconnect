// Web client L3 support: the real stack where a route exists, route interception where it does not.
// - `/api/web/*` (not the sign-in routes): the real response is used unless keyconnect-api answers 501 (wave-0
//   stub); then the shared mock (server/web/src/api/mock.js, the same fixtures vitest uses) answers.
// - Page paths (`/metrics/cost`, ...): until keyconnect-api serves index.html for them (history routing), a 404
//   document is replaced by the web client's index.html.
import type { Page, APIRequestContext, Route } from "@playwright/test";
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
      const real = await route.fetch();
      if (real.status() !== 501) return route.fulfill({ response: real });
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

/** True while keyconnect-api still answers `path` with the 501 stub (tests needing the real route skip). */
export async function isStub(request: APIRequestContext, path: string) {
  return (await request.get(path, { maxRedirects: 0 })).status() === 501;
}
