// Visual regression of every web client page and the group admin dialogs, light and dark (projects in
// visual.config.ts), on fixed data and a fixed clock. Guards style-sheet refactors (group-admins-and-admin-plugin
// stream F: one CSS set for polish.css and surfaces.css): a refactor that changes nothing must keep every baseline.
// Baselines: desktop 1440 px only (light and dark), to limit repo growth. The phone width (390 px) is checked
// without a baseline: no sideways scroll, nothing wider than the screen, a dialog inside the screen.
// Update baselines: npx --prefix tests/e2e playwright test -c tests/e2e/visual.config.ts pages --update-snapshots
import { expect, test, type Page } from "@playwright/test";
import { mockApi, type Overrides } from "./web-api";

const T0 = Date.UTC(2025, 10, 17, 12, 0, 0);
const GA: Overrides = { now: T0, me: { name: "Ana Kovacs", is_group_admin: true } };
const SIZES = [{ name: "desktop", width: 1440, height: 900 }, { name: "phone", width: 390, height: 844 }];
const TOKEN = "q8Zt3VnR0mKa7xYc2LwP5eJh9sGd1BfU4oNiTyE6Hk";
const JOIN = { token: TOKEN, info: { group: "design", kind: "link", inviter: "Kenji Sato", already_member: false, email_matches: null } };

test.use({ timezoneId: "UTC", locale: "en-US" });

async function settle(page: Page) {
  await page.evaluate(() => document.fonts.ready);
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(400); // finite open animations
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== "running"));
}

/** Phone width without a baseline: no sideways page scroll, no visible element past the right edge, a dialog inside
 * the screen. */
async function phoneFits(page: Page, dialog: boolean) {
  const out = await page.evaluate(() => {
    const w = document.documentElement.clientWidth;
    const wide = [...document.querySelectorAll<HTMLElement>("body *")].filter((el) => {
      const r = el.getBoundingClientRect();
      if (!r.width || getComputedStyle(el).visibility === "hidden") return false;
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) { // content scrolled inside its own box is fine
        const ox = getComputedStyle(p).overflowX;
        if (ox === "auto" || ox === "scroll" || ox === "hidden" || ox === "clip") return false;
      }
      return r.right > w + 1;
    }).map((el) => `${el.tagName.toLowerCase()}.${el.className}`);
    return { scroll: document.documentElement.scrollWidth - w, wide: wide.slice(0, 5) };
  });
  expect(out.scroll, `no sideways page scroll (${out.wide.join(", ")})`).toBeLessThanOrEqual(0);
  expect(out.wide, "nothing wider than the screen").toEqual([]);
  if (dialog) {
    const box = (await page.locator("#overlay-root .modal, [data-slot=dialog]").boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(page.viewportSize()!.width);
  }
}

async function shot(page: Page, name: string, path: string, o: Overrides, then?: (page: Page) => Promise<void>) {
  for (const s of SIZES) {
    await page.setViewportSize({ width: s.width, height: s.height });
    await page.clock.setFixedTime(T0);
    await mockApi(page, o);
    await page.goto(path);
    await expect(page.locator("main h1, h1").first()).toBeVisible();
    if (then) await then(page);
    await settle(page);
    if (s.name === "phone") await phoneFits(page, name.startsWith("dialog-"));
    // dialogs: the dialog itself (a full-page shot of a fixed overlay depends on the scroll position)
    else if (name.startsWith("dialog-")) await expect(page.locator("#overlay-root .modal, [data-slot=dialog]")).toHaveScreenshot(`${name}-${s.name}.png`);
    else await expect(page).toHaveScreenshot(`${name}-${s.name}.png`, { fullPage: true });
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
}

const PAGES: [string, string, Overrides][] = [
  ["metrics", "/metrics", GA],
  ["metrics-performance", "/metrics/performance", GA],
  ["metrics-accounts", "/metrics/accounts", GA],
  ["metrics-people", "/metrics/people", GA],
  ["api-access", "/api-access", GA],
  ["download", "/download", GA],
  ["device", "/device", GA],
  ["group-members", "/group/members", GA],
  ["group-accounts", "/group/accounts", GA],
  ["group-sharing", "/group/sharing", GA],
  ["group-audit", "/group/audit", GA],
  ["join", `/join/${TOKEN}`, { join: JOIN }],
  ["join-signed-out", `/join/${TOKEN}`, { join: JOIN, signedOut: true }],
];

for (const [name, path, o] of PAGES) test(`page ${name}`, async ({ page }) => shot(page, name, path, o));

test("dialog invite person", async ({ page }) => shot(page, "dialog-invite-person", "/group/members", GA, async (p) => {
  await p.locator('[data-action="ga-invite"]').click();
  await expect(p.locator("#overlay-root .modal")).toBeVisible();
}));
test("dialog invite link", async ({ page }) => shot(page, "dialog-invite-link", "/group/members", GA, async (p) => {
  await p.locator('[data-action="ga-link-new"]').click();
  await expect(p.locator("#overlay-root .modal")).toBeVisible();
}));
test("dialog group account terms", async ({ page }) => shot(page, "dialog-group-account-terms", "/group/accounts", GA, async (p) => {
  await p.locator('[data-action="ga-acct-connect"]').click();
  await p.locator("#ga-provider").selectOption("claude");
  await p.locator('[data-action="ga-acct-next"]').click();
  await expect(p.locator("#overlay-root .modal")).toContainText("terms");
}));
test("dialog group account paste", async ({ page }) => shot(page, "dialog-group-account-paste", "/group/accounts", GA, async (p) => {
  await p.locator('[data-action="ga-acct-relogin"]').click();
  await p.getByRole("button", { name: "Paste the address instead" }).click();
  await expect(p.locator("#signin-url")).toBeVisible();
}));
test("dialog group account sign-in", async ({ page }) => shot(page, "dialog-group-account-sign-in", "/group/accounts", GA, async (p) => {
  await p.locator('[data-action="ga-acct-relogin"]').click();
  await expect(p.getByRole("link", { name: "Continue with Claude" })).toBeVisible();
}));
