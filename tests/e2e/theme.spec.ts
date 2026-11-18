// L3: the KeyConnect Keycloak login theme (ops/keycloak/theme/keyconnect, mockups/web #/keycloak).
// Runs once per theme project (light, dark, contrast). Its realms are created here through the admin REST API
// (idempotent; users are recreated per project so the projects never share state).
import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import type { Page, Request } from "@playwright/test";
import { expect, expectAccessible, resetSigninLimit, test } from "./fixtures";

const KC = process.env.KC_KEYCLOAK_ADMIN_URL ?? "http://127.0.0.1:18081/auth";
const REALM = "kc-theme";
const PASSWORD = "theme-e2e-password";
const WRONG = "That email and password don't match. Check them and try again.";
const OTP_SECRET = "kc-theme-otp-secret-0123456789"; // Keycloak keys HMAC with the secret's UTF-8 bytes
const THEME: Record<string, string> = { light: "light", dark: "dark", contrast: "contrast" };

function env(name: string): string {
  const line = readFileSync(new URL("../../ops/.env", import.meta.url), "utf8").split("\n").find((l) => l.startsWith(`${name}=`));
  if (!line) throw new Error(`${name} missing in ops/.env`);
  return line.slice(name.length + 1);
}

async function admin(): Promise<(method: string, path: string, body?: unknown) => Promise<Response>> {
  const res = await fetch(`${KC}/realms/master/protocol/openid-connect/token`, {
    method: "POST",
    body: new URLSearchParams({ grant_type: "password", client_id: "admin-cli", username: "bootstrap-admin", password: env("KC_BOOTSTRAP_ADMIN_PASSWORD") }),
  });
  if (!res.ok) throw new Error(`keycloak admin token: ${res.status}`);
  const { access_token } = await res.json();
  return (method, path, body) =>
    fetch(`${KC}/admin/realms${path}`, { method, headers: { Authorization: `Bearer ${access_token}`, "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
}

async function ensureRealm(api: Awaited<ReturnType<typeof admin>>, realm: string, idps: { alias: string; providerId: string; enabled: boolean }[] = []) {
  const res = await api("POST", "", { realm, enabled: true, loginTheme: "keyconnect", rememberMe: true, resetPasswordAllowed: true });
  if (![201, 409].includes(res.status)) throw new Error(`create realm ${realm}: ${res.status}`);
  for (const idp of idps) {
    const body = { ...idp, config: { clientId: "kc-theme-e2e", clientSecret: "not-a-secret" } };
    const r = await api("POST", `/${realm}/identity-provider/instances`, body);
    if (r.status === 409) await api("PUT", `/${realm}/identity-provider/instances/${idp.alias}`, body);
    else if (r.status !== 201) throw new Error(`create idp ${idp.alias}: ${r.status} ${await r.text()}`);
  }
}

async function recreateUser(api: Awaited<ReturnType<typeof admin>>, username: string, extra: Record<string, unknown> = {}, realm = REALM) {
  const found = await (await api("GET", `/${realm}/users?exact=true&username=${encodeURIComponent(username)}`)).json();
  for (const u of found) await api("DELETE", `/${realm}/users/${u.id}`);
  const res = await api("POST", `/${realm}/users`, {
    username, email: `${username}@example.com`, firstName: "Theme", lastName: "Test", enabled: true, emailVerified: true,
    ...extra, credentials: [{ type: "password", value: PASSWORD, temporary: false }, ...((extra.credentials as unknown[]) ?? [])],
  });
  if (res.status !== 201) throw new Error(`create user ${username}: ${res.status} ${await res.text()}`);
}

function totp(secret: string, at = Date.now()): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(at / 30000)));
  const h = createHmac("sha1", Buffer.from(secret, "utf8")).update(counter).digest();
  const o = h[h.length - 1] & 0xf;
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

// Keycloak's own account console starts the login (PKCE, fixed challenge; the test never redeems the code).
const loginUrl = (realm: string) =>
  `/auth/realms/${realm}/protocol/openid-connect/auth?` +
  new URLSearchParams({
    client_id: "account-console", response_type: "code", scope: "openid", code_challenge_method: "S256",
    code_challenge: "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM", redirect_uri: `${process.env.KC_BASE_URL ?? "http://localhost:8480"}/auth/realms/${realm}/account/`,
  });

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
  await resetSigninLimit();
  await page.goto(webLogin);
  await signIn(page, user("canary", info.project.name), PASSWORD);
  await page.getByLabel("New Password").fill(CANARY);
  await page.getByLabel("Confirm password").fill(CANARY);
  await page.getByRole("button", { name: /submit/i }).click();
  await page.waitForURL(inWebClient);
  const again = await (await browser.newContext()).newPage();
  again.context().on("request", (r) => seen.push(r));
  await resetSigninLimit();
  await again.goto(webLogin);
  await signIn(again, user("canary", info.project.name), CANARY);
  await again.waitForURL(inWebClient);

  const carrying = seen.filter((r) => `${r.url()} ${r.postData() ?? ""}`.includes(encodeURIComponent(CANARY)) || `${r.url()} ${r.postData() ?? ""}`.includes(CANARY));
  expect(carrying.length).toBeGreaterThanOrEqual(2);
  expect(carrying.filter((r) => !new URL(r.url()).pathname.startsWith("/auth/")).map((r) => r.url())).toEqual([]);
  expect(seen.filter((r) => new URL(r.url()).pathname.startsWith("/api/") && `${r.url()} ${r.postData() ?? ""}`.includes(CANARY))).toEqual([]);
});
