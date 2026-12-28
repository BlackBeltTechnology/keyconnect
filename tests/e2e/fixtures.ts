// Shared L3 fixtures. `signedIn` gives a page whose browser context has a real web session: it signs in through
// `/api/web/auth/login` and the KeyConnect login page (user ana of global-setup.ts) and ends on /metrics.
// `signInAs` does the same for any page (skipping Keycloak's passkey offer: `skipPasskeyOffer`). `expectAccessible` runs axe.
import AxeBuilder from "@axe-core/playwright";
import { test as base, expect, type Page } from "@playwright/test";
import { connect } from "node:net";
import { USER } from "./global-setup";

/** Every test shares one client IP, and most share one person: clear web-security's limits (sign-ins per address, API
 * calls per person and minute, new API keys per person and hour; redis-kc, test port). */
export function resetRateLimits(): Promise<void> {
  const script = "for _, k in ipairs(redis.call('KEYS', ARGV[1])) do redis.call('DEL', k) end return 0";
  const args = ["EVAL", script, "0", "kc:api:rate:*"];
  const cmd = `*${args.length}\r\n${args.map((a) => `$${Buffer.byteLength(a)}\r\n${a}\r\n`).join("")}`;
  return new Promise((resolve, reject) => {
    const s = connect(Number(process.env.KC_PORT_REDIS_KC ?? 16379), "127.0.0.1", () => s.write(cmd));
    s.once("data", (d) => { s.end(); d.toString().startsWith(":") ? resolve() : reject(new Error(`redis: ${d}`)); });
    s.once("error", reject);
  });
}

/** After a fresh password sign-in in the web client Keycloak offers a passkey ("Add a passkey"): "Not now". */
export async function skipPasskeyOffer(page: Page) {
  await page.locator("#cancelWebAuthnAIA").click();
}

export async function signInAs(page: Page, user: { username: string; password: string } = USER, path = "/metrics") {
  await resetRateLimits();
  await page.goto(path);
  // the web client sends a signed-out browser through /api/web/auth/login to the Keycloak login page
  await page.locator("#username").fill(user.username);
  await page.locator("#password").fill(user.password);
  await page.locator("#kc-login").click();
  await skipPasskeyOffer(page);
  await page.waitForURL((u) => u.pathname === path);
  await expect(page.locator("main h1")).toBeVisible();
}

export const test = base.extend<{ signedIn: Page }>({
  // Parallel projects sign in from one IP: every `/api/web/auth/login` first clears the limits, so
  // web-security's limits (tested in tests/integration) never decide an L3 run.
  context: async ({ context }, use) => {
    await context.route(/\/api\/web\/auth\/login(\?|$)/, async (route) => {
      await resetRateLimits();
      await route.continue();
    });
    await use(context);
  },
  signedIn: async ({ page }, use) => {
    await signInAs(page);
    await use(page);
  },
});

export async function expectAccessible(page: Page) {
  // let entry transitions (modal, toast) finish so contrast is measured on the settled colours
  await page.evaluate(() => Promise.all(document.getAnimations().filter((a) => Number.isFinite(Number(a.effect?.getComputedTiming().endTime))).map((a) => a.finished.catch(() => {}))));
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
}

export { expect };
