// keyconnect-owns-membership 5.0 (L3 on the slot stack): sign-up with email verification (mail catcher), the first
// admin from KEYCONNECT_FIRST_ADMIN_EMAIL (the test example sets admin@example.com), "You need an invite to join
// KeyConnect" for anyone else, and "Your access is suspended". The plugin's "Welcome to KeyConnect" page belongs to
// group-admins-and-admin-plugin; here the first admin is checked through the web client (All groups, is_admin).
import { expect, test, type Page } from "@playwright/test";
import { admin } from "./keycloak-admin";
import { resetSigninLimit, skipPasskeyOffer } from "./fixtures";
import { clearAdmins, membership } from "./membership";

const MAIL = `http://127.0.0.1:${process.env.KC_PORT_MAIL ?? "18025"}`;
const PASSWORD = "Membership-e2e-pass-1";
const FIRST_ADMIN = "admin@example.com";

test.describe.configure({ mode: "serial" });
// one theme project only: the first-admin reset and the fixed email are stack state shared by every project
test.beforeEach(({}, info) => test.skip(info.project.name !== "light", "runs once (light project)"));

async function dropAccount(email: string) {
  const api = await admin();
  const found = await (await api("GET", `/keyconnect/users?exact=true&email=${encodeURIComponent(email)}`)).json();
  for (const u of found) await api("DELETE", `/keyconnect/users/${u.id}`);
}

async function verifyLink(email: string): Promise<string> {
  for (let i = 0; i < 30; i++) {
    const list = await (await fetch(`${MAIL}/api/v1/search?query=${encodeURIComponent(`to:${email}`)}`)).json();
    const msg = list.messages?.[0];
    if (msg) {
      const full = await (await fetch(`${MAIL}/api/v1/message/${msg.ID}`)).json();
      const m = /https?:\/\/[^\s"<>]+login-actions\/action-token[^\s"<>]+/.exec(full.Text ?? full.HTML ?? "");
      if (m) return m[0].replace(/&amp;/g, "&");
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error(`no verification mail for ${email}`);
}

async function signUp(page: Page, email: string, username: string) {
  await resetSigninLimit();
  await fetch(`${MAIL}/api/v1/messages`, { method: "DELETE" });
  await page.goto("/metrics");
  await page.locator("#kc-registration a").click();
  await page.locator("#email").fill(email);
  await page.locator("#username").fill(username);
  await page.locator("#firstName").fill("Lea");
  await page.locator("#lastName").fill("Park");
  await page.locator("#password").fill(PASSWORD);
  await page.locator("#password-confirm").fill(PASSWORD);
  await page.locator("#kc-register").click();
  await expect(page.locator("body")).toContainText(/verify your email|Verify email/i);
  await page.goto(await verifyLink(email));
  // after the verification Keycloak may still ask for the new account's password, a password confirmation (the
  // browser flow's step) and offer a passkey; the app is reached after them
  for (let i = 0; i < 5 && new URL(page.url()).pathname.startsWith("/auth/"); i++) {
    if (await page.locator("#password-new").isVisible().catch(() => false)) {
      await page.locator("#password-new").fill(PASSWORD);
      await page.locator("#password-confirm").fill(PASSWORD);
      await page.locator("#kc-update-password").click();
    } else if (await page.locator("#kc-login").isVisible().catch(() => false)) {
      await page.locator("#password").fill(PASSWORD);
      await page.locator("#kc-login").click();
    } else if (await page.locator("#cancelWebAuthnAIA").isVisible().catch(() => false)) {
      await skipPasskeyOffer(page);
    } else {
      await page.waitForTimeout(500);
    }
    await page.waitForLoadState("load");
  }
  await page.waitForURL((u) => u.pathname.startsWith("/metrics") || u.pathname === "/", { timeout: 30_000 });
}

test("the first verified sign-up with KEYCONNECT_FIRST_ADMIN_EMAIL becomes realm admin", async ({ page }) => {
  await dropAccount(FIRST_ADMIN);
  clearAdmins(); // a fresh install: no active admin
  await signUp(page, FIRST_ADMIN, `first-${Date.now()}`);
  const me = await (await page.request.get("/api/web/me")).json();
  expect(me.is_admin).toBe(true);
  await page.goto("/metrics");
  await expect(page.locator('[data-action="metrics-scope"]').filter({ hasText: "All groups" })).toBeVisible();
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
  await page.goto("/metrics");
  await expect(page.getByText("Your access is suspended")).toBeVisible();
});
