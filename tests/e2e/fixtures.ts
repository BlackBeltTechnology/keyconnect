// Shared L3 fixtures. `signedIn` gives a page whose browser context has signed in through the Keycloak
// login page. Until the web BFF exists (web-security group) it signs in to the Keycloak account console;
// then it switches to /api/web/auth/login and keeps the same shape. `expectAccessible` runs axe.
import AxeBuilder from "@axe-core/playwright";
import { test as base, expect, type Page } from "@playwright/test";
import { REALM, USER } from "./global-setup";

export const test = base.extend<{ signedIn: Page }>({
  signedIn: async ({ page }, use) => {
    await page.goto(`/auth/realms/${REALM}/account`);
    // Keycloak's stable form ids (#username, #password, #kc-login); the KeyConnect theme keeps them.
    await page.locator("#username").fill(USER.username);
    await page.locator("#password").fill(USER.password);
    await page.locator("#kc-login").click();
    await page.waitForURL(new RegExp(`/auth/realms/${REALM}/account`));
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
