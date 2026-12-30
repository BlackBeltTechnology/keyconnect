// L3: the KeyConnect Keycloak login theme (ops/keycloak/theme/keyconnect, mockups/web #/keycloak).
// Runs once per theme project (light, dark, contrast). Its realms are created here through the admin REST API
// (idempotent; users are recreated per project so the projects never share state).
import type { Page, Request } from "@playwright/test";
import { expect, expectAccessible, resetRateLimits, skipPasskeyOffer, test } from "./fixtures";
import { admin, ensureRealm, loginUrl, PASSWORD, recreateUser, totp } from "./keycloak-admin";

const REALM = "kc-theme";
const WRONG = "That email and password don't match. Check them and try again.";
const OTP_SECRET = "kc-theme-otp-secret-0123456789"; // Keycloak keys HMAC with the secret's UTF-8 bytes
const THEME: Record<string, string> = { light: "light", dark: "dark", contrast: "contrast" };

// The web client's sign-in (web BFF, `keyconnect` realm, KeyConnect theme).
const webLogin = "/api/web/auth/login?return_to=%2Fmetrics";

async function signIn(page: Page, username: string, password: string) {
  await page.getByLabel("Email").fill(username);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

const user = (base: string, project: string) => `${base}-${project}`;

test.beforeAll(async ({}, info) => {
  const api = await admin();
  await ensureRealm(api, REALM);
  await recreateUser(api, user("ana", info.project.name));
  await recreateUser(api, user("otp-admin", info.project.name), {
    credentials: [{ type: "otp", userLabel: "Phone", secretData: JSON.stringify({ value: OTP_SECRET }), credentialData: JSON.stringify({ subType: "totp", digits: 6, period: 30, algorithm: "HmacSHA1", counter: 0 }) }],
  });
  await recreateUser(api, user("canary", info.project.name), { requiredActions: ["UPDATE_PASSWORD"] }, "keyconnect");
  await ensureRealm(api, "kc-theme-idp-none");
  await ensureRealm(api, "kc-theme-idp-github", [{ alias: "github", providerId: "github", enabled: true }]);
  await ensureRealm(api, "kc-theme-idp-both", [{ alias: "github", providerId: "github", enabled: true }, { alias: "google", providerId: "google", enabled: true }]);
  await ensureRealm(api, "kc-theme-idp-google-off", [{ alias: "github", providerId: "github", enabled: true }, { alias: "google", providerId: "google", enabled: false }]);
});

test("login page matches the mockup, follows the system theme and passes axe (10.4)", async ({ page }, info) => {
  await page.goto(loginUrl(REALM));
  await expect(page.locator("html")).toHaveAttribute("data-theme", THEME[info.project.name]);
  await expect(page.getByRole("heading", { level: 1, name: "One team. Every AI subscription." })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: "Sign in" })).toBeVisible();
  await expect(page.getByLabel("Email")).toBeFocused();
  await expect(page.getByRole("link", { name: "Forgot password?" })).toBeVisible();
  await expect(page.getByLabel("Keep me signed in on this device")).toBeVisible();
  await expect(page.locator(".lg-shot img:visible")).toHaveAttribute("src", info.project.name === "light" ? /app-light\.png$/ : /app-dark\.png$/);
  await expectAccessible(page);
});

test("login page carries no inline script and runs under a strict CSP (10.4)", async ({ page }) => {
  const violations: string[] = [];
  page.on("console", (m) => m.text().includes("Content Security Policy") && violations.push(m.text()));
  await page.route(/\/protocol\/openid-connect\/auth\?/, async (route) => {
    const res = await route.fetch();
    await route.fulfill({ response: res, headers: { ...res.headers(), "content-security-policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; object-src 'none'" } });
  });
  await page.goto(loginUrl(REALM));
  expect(await page.locator("script:not([src])").count()).toBe(0);
  const handlers = await page.evaluate(() => [...document.querySelectorAll("*")].flatMap((el) => [...el.attributes].filter((a) => a.name.startsWith("on")).map((a) => a.name)));
  expect(handlers).toEqual([]);
  await expect(page.locator("#kc-theme")).toBeVisible(); // login.js ran
  await page.getByRole("button", { name: "Show password" }).click();
  await expect(page.getByLabel("Password", { exact: true })).toHaveAttribute("type", "text");
  await expect(page.getByRole("button", { name: "Hide password" })).toHaveAttribute("aria-pressed", "true");
  expect(violations).toEqual([]);
});

test("theme button cycles System, Light, Dark, High contrast and is remembered (10.4)", async ({ page }) => {
  await page.goto(loginUrl(REALM));
  const btn = page.locator("#kc-theme");
  await expect(btn).toHaveAttribute("aria-label", /^Theme: System \(.+\)\. Switch to light$/);
  await btn.click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await btn.click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await btn.click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "contrast");
  await expect(btn).toHaveAttribute("aria-label", "Theme: High contrast. Switch to system");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "contrast");
});

test("panels stack on small screens (10.4)", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(loginUrl(REALM));
  const brand = await page.locator(".lg-brand").boundingBox();
  const form = await page.locator(".lg-form").boundingBox();
  expect(brand!.y + brand!.height).toBeLessThanOrEqual(form!.y + 1);
  expect(Math.abs(brand!.x - form!.x)).toBeLessThan(1);
});

test("Use a passkey shows without scrolling: small windows and phones", async ({ page }) => {
  for (const [width, height] of [[860, 790], [390, 664], [375, 667]]) {
    await page.setViewportSize({ width, height });
    await page.goto(webLogin);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByRole("button", { name: "Use a passkey" })).toBeInViewport({ ratio: 1 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if (process.env.KC_SHOTS) await page.screenshot({ path: `${process.env.KC_SHOTS}/${test.info().project.name}-sign-in-${width}.png` });
  }
});

test("sign up: the password rules show before any error, and every field is marked as required", async ({ page }) => {
  await page.goto(`${webLogin}&create=1`);
  await expect(page.locator("#kc-page-title")).toHaveText("Create your account");
  await expect(page.locator("#password")).toHaveAccessibleDescription("At least 8 characters, and not your email address.");
  for (const id of ["email", "password", "password-confirm"]) await expect(page.locator(`label[for="${id}"]`)).toContainText("*");
  await expectAccessible(page);
});

test("wrong password: same alert for a known and an unknown email, focus on password (11.43)", async ({ page }, info) => {
  await page.goto(loginUrl(REALM));
  await signIn(page, `${user("ana", info.project.name)}@example.com`, "not-the-password");
  const alert = page.getByRole("alert");
  await expect(alert).toHaveText(WRONG);
  await expect(page.getByLabel("Password", { exact: true })).toBeFocused();
  const known = await page.locator(".lg-card").innerText();
  await expectAccessible(page);

  await page.goto(loginUrl(REALM));
  await signIn(page, "nobody-here@example.com", "not-the-password");
  await expect(alert).toHaveText(WRONG);
  await expect(page.getByLabel("Password", { exact: true })).toBeFocused();
  const unknown = await page.locator(".lg-card").innerText();
  expect(unknown.replace("nobody-here@example.com", "")).toBe(known.replace(`${user("ana", info.project.name)}@example.com`, ""));
});

test("missing field: alert and focus on the email field (10.4)", async ({ page }) => {
  await page.goto(loginUrl(REALM));
  await page.getByLabel("Password", { exact: true }).fill("something");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toHaveText("Enter your email and password.");
  await expect(page.getByLabel("Email")).toBeFocused();
});

test("second step: malformed codes are refused with focus on the code, a valid TOTP signs in (11.28)", async ({ page }, info) => {
  await page.goto(loginUrl(REALM));
  await signIn(page, user("otp-admin", info.project.name), PASSWORD);
  await expect(page.getByRole("heading", { name: "Two-step verification" })).toBeVisible();
  await page.waitForLoadState("load"); // login.js's client-side code check must be attached before the first submit
  const code = page.getByLabel("Verification code");
  for (const bad of ["12345", "12a456", ""]) {
    await code.fill(bad);
    await page.getByRole("button", { name: "Verify and sign in" }).click();
    await expect(page.getByText("Enter the 6-digit code.", { exact: true })).toBeVisible();
    await expect(code).toBeFocused();
    await expect(page).toHaveURL(/login-actions|openid-connect\/auth/);
  }
  await expectAccessible(page);
  await code.fill(totp(OTP_SECRET));
  await page.getByRole("button", { name: "Verify and sign in" }).click();
  await page.waitForURL(new RegExp(`/auth/realms/${REALM}/account`));
});

const IDP_CASES: [string, string[]][] = [
  ["kc-theme-idp-none", []],
  ["kc-theme-idp-github", ["Continue with GitHub"]],
  ["kc-theme-idp-both", ["Continue with GitHub", "Continue with Google"]],
  ["kc-theme-idp-google-off", ["Continue with GitHub"]],
];
for (const [realm, buttons] of IDP_CASES) {
  test(`identity-provider buttons follow configuration: ${realm} (10.58, 11.26)`, async ({ page }) => {
    await page.goto(loginUrl(realm));
    await expect(page.getByRole("heading", { level: 2, name: "Sign in" })).toBeVisible();
    await expect(page.locator("#kc-social-providers a")).toHaveText(buttons);
    await expect(page.getByRole("link", { name: /Google/ })).toHaveCount(buttons.some((b) => b.includes("Google")) ? 1 : 0);
    await expect(page.getByRole("separator")).toHaveCount(buttons.length ? 1 : 0);
  });
}

test("passwords go only to Keycloak under /auth during sign-in and password reset (10.23)", async ({ browser }, info) => {
  const CANARY = "P@ss-canary-91";
  const seen: Request[] = [];
  const context = await browser.newContext();
  context.on("request", (r) => seen.push(r));
  const page = await context.newPage();
  // the real path: the web BFF starts the login in the keyconnect realm and ends in the web client
  const inWebClient = (u: URL) => u.pathname === "/metrics";
  await resetRateLimits();
  await page.goto(webLogin);
  await signIn(page, user("canary", info.project.name), PASSWORD);
  await page.getByLabel("New Password").fill(CANARY);
  await page.getByLabel("Confirm password").fill(CANARY);
  await page.getByRole("button", { name: "Save password" }).click();
  await skipPasskeyOffer(page);
  await page.waitForURL(inWebClient);
  const again = await (await browser.newContext()).newPage();
  again.context().on("request", (r) => seen.push(r));
  await resetRateLimits();
  await again.goto(webLogin);
  await signIn(again, user("canary", info.project.name), CANARY);
  await skipPasskeyOffer(again);
  await again.waitForURL(inWebClient);

  const carrying = seen.filter((r) => `${r.url()} ${r.postData() ?? ""}`.includes(encodeURIComponent(CANARY)) || `${r.url()} ${r.postData() ?? ""}`.includes(CANARY));
  expect(carrying.length).toBeGreaterThanOrEqual(2);
  expect(carrying.filter((r) => !new URL(r.url()).pathname.startsWith("/auth/")).map((r) => r.url())).toEqual([]);
  expect(seen.filter((r) => new URL(r.url()).pathname.startsWith("/api/") && `${r.url()} ${r.postData() ?? ""}`.includes(CANARY))).toEqual([]);
});
