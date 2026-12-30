// Visual regression: the web Accounts tab split bar against the approved mockup
// (openspec/changes/archive/2026-11-20-build-keyconnect-gateway/mockups/web, Metrics -> Accounts, "Claude Max 20x").
// Config: visual.config.ts (Vite dev server + `mockApi`, no stack), projects light and dark.
// - "mock parity": the real bars on the mockup's data must match baselines screenshotted FROM THE MOCKUP.
//   Regenerate those baselines from the mockup (never from the real client):
//   MOCK_URL=http://localhost:<port> npx --prefix tests/e2e playwright test -c tests/e2e/visual.config.ts -g "baseline from mockup"
//   (serve the mockup dir statically first).
// - "outside": Outside KeyConnect is not drawn in the mockup; its baseline is the real bar (`--update-snapshots`).
import { writeFileSync, mkdirSync } from "node:fs";
import { dirname } from "node:path";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { mockApi } from "./web-api";

const WIDTH = 480; // fixed bar width so mockup and client compare pixel for pixel
const meta = (q: Record<string, string>) => ({ scope: q.scope, range: q.range, bucket_s: 900, start: "", end: "", no_group: false });
const win = (window: string, used_pct: number, owner_pct: number, gifts_pct: number, group_pct: number) =>
  ({ window, used_pct, reset_at: null, owner_pct, gifts_pct, group_pct, outside_pct: Math.max(0, used_pct - owner_pct - gifts_pct - group_pct) });
const account = (windows: unknown[]) => ({
  accounts: (q: Record<string, string>) => ({ status: 200, body: { meta: meta(q), accounts: [{ id: "a-1", label: "Claude Max 20x",
    owner: { user_id: "u-ana", name: "Ana Lima" }, plan: "subscription_window", status: "active", windows,
    spend_7d_usd: null, weekly_budget_usd: 200, value_this_month_usd: 1400, fee_usd: 200 }] } }),
});
// the mockup's Claude Max 20x windows (js/data/mock.js): 5-hour 46% (30/9/7), Weekly 62% (41/12/9)
const MOCK_STATE = [win("5h", 46, 30, 9, 7), win("7d", 62, 41, 12, 9)];

async function bars(page: Page): Promise<Locator> {
  const q = page.locator("tbody tr").first().locator(".quota");
  await expect(q.first()).toBeVisible();
  // CSSOM writes are allowed under the strict CSP (no style attribute is parsed)
  await q.evaluateAll((els, w) => els.forEach((el) => { (el as HTMLElement).style.width = `${w}px`; }), WIDTH);
  // at the part of a pixel of the mockup's baselines, whatever the width of the columns before it
  await q.evaluateAll((els) => els.forEach((el) => { const x = el.getBoundingClientRect().x; Object.assign((el as HTMLElement).style, { position: "relative", left: `${Math.ceil(x) + 0.046875 - x}px` }); }));
  await page.evaluate(() => document.fonts.ready);
  return q;
}

test("baseline from mockup", async ({ page }, info) => {
  test.skip(!process.env.MOCK_URL, "set MOCK_URL to regenerate the mockup baselines");
  await page.goto(`${process.env.MOCK_URL}/#/metrics/accounts`);
  const q = await bars(page);
  for (const [i, name] of ["bar-5h.png", "bar-weekly.png"].entries()) {
    const path = info.snapshotPath(name); // shared with "mock parity" (template has no test title)
    mkdirSync(dirname(path), { recursive: true });
    writeFileSync(path, await q.nth(i).screenshot({ animations: "disabled" }));
  }
});

test("mock parity", async ({ page }) => {
  await mockApi(page, account(MOCK_STATE));
  await page.goto("/metrics/accounts");
  const q = await bars(page);
  await expect(q).toHaveCount(2);
  await expect(q.nth(0)).toHaveScreenshot("bar-5h.png");
  await expect(q.nth(1)).toHaveScreenshot("bar-weekly.png");
});

test("outside", async ({ page }) => {
  // staging state: every use outside KeyConnect (93%), plus a mixed window with 8% outside
  await mockApi(page, account([win("5h", 93, 0, 0, 0), win("7d", 40, 20, 6, 6)]));
  await page.goto("/metrics/accounts");
  const q = await bars(page);
  // DOM: segment order and direct labels; zero segments hidden
  const kinds = (b: Locator) => b.locator(".quota-seg").evaluateAll((els) => els.map((e) => e.className.replace("quota-seg ", "")));
  const keys = (b: Locator) => b.locator(".quota-key-item").evaluateAll((els) => els.map((e) => e.textContent!.replace(/\s+/g, " ").trim()));
  expect(await kinds(q.nth(0))).toEqual(["outside"]);
  expect(await keys(q.nth(0))).toEqual(["Outside KeyConnect 93%"]);
  await expect(q.nth(0).locator(".quota-top")).toHaveText(/5-hour window\s*93% used/);
  expect(await kinds(q.nth(1))).toEqual(["owner", "grant", "public", "outside"]);
  expect(await keys(q.nth(1))).toEqual(["You 20%", "Gifts 6%", "Group 6%", "Outside KeyConnect 8%"]);
  // no left inset: the first fill starts flush with the track
  const track = (await q.nth(0).locator(".quota-track").boundingBox())!;
  const first = (await q.nth(0).locator(".quota-seg").first().boundingBox())!;
  expect(first.x).toBe(track.x);
  await expect(q.nth(0)).toHaveScreenshot("bar-outside-all.png");
  await expect(q.nth(1)).toHaveScreenshot("bar-outside-mixed.png");
});
