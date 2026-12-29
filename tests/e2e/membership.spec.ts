// L3 on the slot stack, which has no mail server (group-admins-and-admin-plugin D5): the first admin through the
// server command `jobs admin-password`, a new person through a one-person invite link (sign up, then in the group with
// no confirmation mail), "You need an invite to join KeyConnect" for anyone else, and "Your access is suspended".
import { expect, test, type Page } from "@playwright/test";
import { admin } from "./keycloak-admin";
import { resetRateLimits, skipPasskeyOffer } from "./fixtures";
import { adminPassword, clearAdmins, membership } from "./membership";

const PASSWORD = "Membership-e2e-pass-1";
const FIRST_ADMIN = "admin@example.com"; // KEYCONNECT_FIRST_ADMIN_EMAIL of the test example

test.describe.configure({ mode: "serial" });
// one theme project only: the first-admin reset and the fixed email are stack state shared by every project
test.beforeEach(({}, info) => test.skip(info.project.name !== "light", "runs once (light project)"));

async function dropAccount(email: string) {
  const api = await admin();
  const found = await (await api("GET", `/keyconnect/users?exact=true&email=${encodeURIComponent(email)}`)).json();
  for (const u of found) await api("DELETE", `/keyconnect/users/${u.id}`);
}

async function fillSignUp(page: Page, email: string, username: string, first = "Lea") {
  await page.locator("#email").fill(email);
  await page.locator("#username").fill(username);
  await page.locator("#firstName").fill(first);
  await page.locator("#lastName").fill("Park");
  await page.locator("#password").fill(PASSWORD);
  await page.locator("#password-confirm").fill(PASSWORD);
  await page.locator("#kc-register").click();
  await intoTheApp(page);
}

/** Past Keycloak's own steps (a new password after a temporary one, the name of a new admin, the passkey offer). */
async function intoTheApp(page: Page) {
  for (let i = 0; i < 20 && new URL(page.url()).pathname.startsWith("/auth/"); i++) {
    if (await page.locator("#password-new").isVisible().catch(() => false)) {
      await page.locator("#password-new").fill(PASSWORD);
      await page.locator("#password-confirm").fill(PASSWORD);
      await page.locator("#kc-update-password").click();
    } else if (await page.locator("#lastName").isVisible().catch(() => false)) { // the first admin's own name
      await page.locator("#firstName").fill("Alice");
      await page.locator("#lastName").fill("Stone");
      await page.locator("#kc-page-title ~ * button[type=submit], form button[type=submit], form input[type=submit]").first().click();
    } else if (await page.locator("#cancelWebAuthnAIA").isVisible().catch(() => false)) {
      await skipPasskeyOffer(page);
    } else await page.waitForTimeout(500);
    await page.waitForLoadState("load");
  }
}

async function signUp(page: Page, email: string, username: string) {
  await resetRateLimits();
  await page.goto("/metrics");
  await page.locator("#kc-registration a").click();
  await fillSignUp(page, email, username);
  await page.waitForURL((u) => u.pathname.startsWith("/metrics") || u.pathname === "/", { timeout: 30_000 });
}

test("the first realm admin: a stranger with the same email gets nothing; the server command does it", async ({ page, browser }) => {
  test.setTimeout(120_000);
  await dropAccount(FIRST_ADMIN);
  clearAdmins(); // a fresh install: no active admin
  const stranger = await (await browser.newContext()).newPage();
  await signUp(stranger, FIRST_ADMIN, `stranger-${Date.now()}`);
  expect((await (await stranger.request.get("/api/web/me")).json()).is_admin).toBe(false);
  expect(() => adminPassword()).toThrow(/--replace/);
  const temporary = adminPassword("--replace");
  await resetRateLimits();
  await page.goto("/metrics");
  await expect(page.locator("body")).not.toContainText("Forgot password");
  await page.locator("#username").fill(FIRST_ADMIN);
  await page.locator("#password").fill(temporary);
  await page.locator("#kc-login").click();
  await intoTheApp(page);
  await page.waitForURL((u) => u.pathname.startsWith("/metrics"), { timeout: 30_000 });
  expect((await (await page.request.get("/api/web/me")).json()).is_admin).toBe(true);
});

test("Invite person: open the link, create an account, in the group; the link is used up", async ({ page, browser }) => {
  test.setTimeout(120_000);
  const group = `invited-${Date.now().toString(36)}`;
  const id = membership("group-ensure", group).group as string;
  // the group admin, made like the others here
  const ana = await (await browser.newContext()).newPage();
  await signUp(ana, `ana-${Date.now()}@example.com`, `ana-${Date.now()}`);
  const { user_id } = await (await ana.request.get("/api/web/me")).json();
  membership("home", user_id, id);
  membership("grant", user_id, "keyconnect-group-admin");
  await ana.goto("/group/members");
  await ana.locator('[data-action="ga-invite"]').click();
  const link = new URL(await ana.getByRole("dialog").locator("code").innerText()).pathname;

  await resetRateLimits();
  await page.goto(link);
  await page.getByRole("button", { name: "Create account" }).click();
  await fillSignUp(page, `newbie-${Date.now()}@example.com`, `newbie-${Date.now()}`, "Nora");
  await page.waitForURL((u) => u.pathname.startsWith("/metrics"), { timeout: 30_000 });
  const me = await (await page.request.get("/api/web/me")).json();
  expect(me.group.name).toBe(group);

  await ana.reload();
  await expect(ana.locator("tbody tr", { hasText: "One person" })).toContainText("Nora Park");
  await expect(ana.locator("tbody tr", { hasText: "newbie-" })).toContainText("(not confirmed)");
  const late = await (await browser.newContext()).newPage();
  await late.goto(link);
  await expect(late.getByText("This invite link is invalid or has expired")).toBeVisible();
});

test("anyone else signing up sees You need an invite to join KeyConnect", async ({ page }) => {
  const email = `newcomer-${Date.now()}@example.com`;
  await signUp(page, email, `newcomer-${Date.now()}`);
  await expect(page.getByText("You need an invite to join KeyConnect")).toBeVisible();
  await expect(page.getByText("Ask a group admin for an invite link.")).toBeVisible();
  const me = await (await page.request.get("/api/web/me")).json();
  expect(me.is_admin).toBe(false);
});

test("a suspended person sees Your access is suspended", async ({ page }) => {
  const email = `leaver-${Date.now()}@example.com`;
  await signUp(page, email, `leaver-${Date.now()}`);
  const me = await (await page.request.get("/api/web/me")).json();
  membership("suspend", me.user_id as string);
  await page.goto("/metrics"); // the session has ended: signing in again says why
  await page.locator("#password").fill(PASSWORD);
  await page.locator("#kc-login").click();
  await intoTheApp(page);
  await expect(page.getByText("Your access is suspended")).toBeVisible();
});
