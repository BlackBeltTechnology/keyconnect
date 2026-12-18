// Visual regression of every web client page and the group admin dialogs, light and dark (projects in
// visual.config.ts), desktop and phone widths, on fixed data and a fixed clock. Guards style-sheet refactors
// (group-admins-and-admin-plugin stream F: one CSS set for polish.css and surfaces.css): a refactor that changes
// nothing must keep every baseline.
// Update baselines: npx --prefix tests/e2e playwright test -c tests/e2e/visual.config.ts pages --update-snapshots
import { expect, test, type Page } from "@playwright/test";
import { mockApi, type Overrides } from "./web-api";

const T0 = Date.UTC(2025, 10, 17, 12, 0, 0);
const GA: Overrides = { me: { name: "Ana Kovacs", is_group_admin: true } };
const SIZES = [{ name: "desktop", width: 1440, height: 900 }, { name: "phone", width: 390, height: 844 }];
const CARD = [{ id: "inv-9", group: { id: "g-design", name: "design" }, inviter: "Kenji Sato", home_group: "platform", expires_at: "2025-11-24T12:00:00Z" }];
const TOKEN = "q8Zt3VnR0mKa7xYc2LwP5eJh9sGd1BfU4oNiTyE6Hk";
const JOIN = { token: TOKEN, info: { group: "design", kind: "link", inviter: "Kenji Sato", already_member: false, email_matches: null } };

test.use({ timezoneId: "UTC", locale: "en-US" });

async function settle(page: Page) {
  await page.evaluate(() => document.fonts.ready);
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(400); // finite open animations
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== "running"));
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
    // dialogs: the dialog itself (a full-page shot of a fixed overlay depends on the scroll position)
    if (name.startsWith("dialog-")) await expect(page.locator("#overlay-root .modal")).toHaveScreenshot(`${name}-${s.name}.png`);
    else await expect(page).toHaveScreenshot(`${name}-${s.name}.png`, { fullPage: true });
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
}

const PAGES: [string, string, Overrides][] = [
  ["metrics", "/metrics", GA],
  ["metrics-cost", "/metrics/cost", GA],
  ["metrics-reliability", "/metrics/reliability", GA],
  ["metrics-accounts", "/metrics/accounts", GA],
  ["metrics-people", "/metrics/people", GA],
  ["api-access", "/api-access", GA],
  ["download", "/download", GA],
  ["device", "/device", GA],
  ["group-members", "/group/members", GA],
  ["group-accounts", "/group/accounts", GA],
  ["group-order", "/group/order", GA],
  ["group-sharing", "/group/sharing", GA],
  ["group-audit", "/group/audit", GA],
  ["invitation-card", "/metrics", { ...GA, invitationCards: CARD }],
  ["join", `/join/${TOKEN}`, { join: JOIN }],
  ["join-signed-out", `/join/${TOKEN}`, { join: JOIN, signedOut: true }],
];

for (const [name, path, o] of PAGES) test(`page ${name}`, async ({ page }) => shot(page, name, path, o));

test("dialog add person", async ({ page }) => shot(page, "dialog-add-person", "/group/members", GA, async (p) => {
  await p.locator('[data-action="ga-add"]').click();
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
  await expect(p.locator("#overlay-root .modal")).toContainText("Paste the address");
}));
