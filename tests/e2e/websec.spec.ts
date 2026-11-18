// WP-websec L3 (spec web-security), once per theme project, against the real stack: device revoke from the web
// client with real desktop sessions (10.59 F310), strict CSP and no `style` attribute on every page (10.60 F311),
// a lost login cookie at the callback (10.66 X317). Each test that needs its own devices makes its own user.
import { createHash, randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";
import type { Browser, Page } from "@playwright/test";
import { expect, signInAs, test } from "./fixtures";
import { GROUP, REALM } from "./global-setup";
import { PAGES } from "./web-api";

const BASE = process.env.KC_BASE_URL ?? `http://localhost:${process.env.KEYCONNECT_HTTP_PORT ?? 8480}`;
const KC = process.env.KC_KEYCLOAK_ADMIN_URL ?? "http://127.0.0.1:18081/auth";
const ISSUER = `${BASE}/auth/realms/${REALM}`;
const LOOPBACK = "http://127.0.0.1:53682/callback";
const APP = { "X-KeyConnect-App": "1.0.0" };
type User = { username: string; password: string };

function env(name: string): string {
  const line = readFileSync(new URL("../../ops/.env", import.meta.url), "utf8").split("\n").find((l) => l.startsWith(`${name}=`));
  if (!line) throw new Error(`${name} missing in ops/.env`);
  return line.slice(name.length + 1);
}

/** A fresh user in GROUP (Keycloak admin REST on the test-only port). */
async function newUser(): Promise<User> {
  const tok = await fetch(`${KC}/realms/master/protocol/openid-connect/token`, {
    method: "POST",
    body: new URLSearchParams({ grant_type: "password", client_id: "admin-cli", username: "bootstrap-admin", password: env("KC_BOOTSTRAP_ADMIN_PASSWORD") }),
  });
  const h = { Authorization: `Bearer ${(await tok.json()).access_token}`, "Content-Type": "application/json" };
  const base = `${KC}/admin/realms/${REALM}`;
  const user = { username: `wsl3-${randomBytes(4).toString("hex")}`, password: randomBytes(12).toString("hex") };
  const made = await fetch(`${base}/users`, {
    method: "POST",
    headers: h,
    body: JSON.stringify({ username: user.username, email: `${user.username}@test.invalid`, firstName: "Ws", lastName: "Lthree", enabled: true, emailVerified: true, credentials: [{ type: "password", value: user.password, temporary: false }] }),
  });
  expect(made.status).toBe(201);
  const uid = made.headers.get("location")!.split("/").pop();
  const [g] = await (await fetch(`${base}/groups?exact=true&search=${GROUP}`, { headers: h })).json();
  expect((await fetch(`${base}/users/${uid}/groups/${g.id}`, { method: "PUT", headers: h })).status).toBe(204);
  return user;
}

/** kc-desktop sign-in as the app does it (Authorization Code + PKCE, loopback redirect), in its own browser
 * context so it gets its own Keycloak offline session; registers the device label. Returns the bearer headers. */
async function desktopSignIn(browser: Browser, user: User, label: string): Promise<Record<string, string>> {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  const verifier = randomBytes(32).toString("base64url");
  const challenge = createHash("sha256").update(verifier).digest("base64url");
  const q = new URLSearchParams({ response_type: "code", client_id: "kc-desktop", redirect_uri: LOOPBACK, scope: "openid offline_access", state: "s", code_challenge: challenge, code_challenge_method: "S256" });
  await page.goto(`${ISSUER}/protocol/openid-connect/auth?${q}`);
  await page.locator("#username").fill(user.username);
  await page.locator("#password").fill(user.password);
  const back = page.waitForRequest((r) => r.url().startsWith(LOOPBACK)); // nothing listens; the URL is enough
  await page.locator("#kc-login").click();
  const code = new URL((await back).url()).searchParams.get("code") ?? "";
  expect(code).not.toBe("");
  await ctx.close();
  const tok = await fetch(`${ISSUER}/protocol/openid-connect/token`, {
    method: "POST",
    body: new URLSearchParams({ grant_type: "authorization_code", client_id: "kc-desktop", code, redirect_uri: LOOPBACK, code_verifier: verifier }),
  });
  expect(tok.status).toBe(200);
  const h = { Authorization: `Bearer ${(await tok.json()).access_token}`, ...APP };
  await registerDevice(h, label);
  return h;
}

async function registerDevice(h: Record<string, string>, label: string) {
  const r = await fetch(`${BASE}/api/app/device`, { method: "PUT", headers: { ...h, "Content-Type": "application/json" }, body: JSON.stringify({ label, app_version: "1.0.0" }) });
  expect(r.status).toBe(200);
}

async function appStatus(h: Record<string, string>): Promise<number> {
  return (await fetch(`${BASE}/api/app/me`, { headers: h })).status;
}

async function openDevices(page: Page) {
  await page.getByRole("button", { name: "Signed-in devices" }).click();
  return page.getByRole("dialog", { name: "Signed-in devices" });
}

test("F310 rename ThinkPad, reload, revoke MacBook Pro: only Work laptop left, web and ThinkPad still 200", async ({ page, browser }) => {
  const user = await newUser();
  const mac = await desktopSignIn(browser, user, "MacBook Pro");
  const pad = await desktopSignIn(browser, user, "ThinkPad");
  await signInAs(page, user);
  await expect(await openDevices(page)).toContainText("ThinkPad");
  await registerDevice(pad, "Work laptop"); // the app sends its edited label when it signs in again
  await page.reload();
  const dialog = await openDevices(page);
  await expect(dialog).toContainText("Work laptop");
  await expect(dialog).not.toContainText("ThinkPad");
  await dialog.getByRole("row", { name: /MacBook Pro/ }).getByRole("button", { name: "Revoke" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Device signed out" })).toBeVisible();
  await expect(dialog.getByRole("row", { name: /MacBook Pro/ })).toHaveCount(0);
  await expect(dialog).toContainText("Work laptop");
  expect((await page.request.get("/api/web/me")).status()).toBe(200);
  expect(await appStatus(pad)).toBe(200);
  expect(await appStatus(mac)).toBe(401);
});

test("F311 every page: no CSP violation event and no style attribute", async ({ signedIn: page }) => {
  await page.addInitScript(() => {
    (window as unknown as { cspv: string[] }).cspv = [];
    document.addEventListener("securitypolicyviolation", (e) => (window as unknown as { cspv: string[] }).cspv.push(`${e.violatedDirective} ${e.blockedURI}`));
  });
  for (const path of PAGES) {
    await page.goto(path);
    await expect(page.locator("main h1")).toBeVisible();
    await page.waitForLoadState("networkidle");
    expect(await page.evaluate(() => (window as unknown as { cspv: string[] }).cspv), path).toEqual([]);
    expect(await page.locator("[style]").count(), path).toBe(0);
  }
});

test("X317 login cookie lost before the callback: no session, the sign-in starts again, no token anywhere", async ({ page, context }) => {
  const user = await newUser();
  await page.goto("/metrics");
  await expect(page.locator("#username")).toBeVisible();
  await context.clearCookies({ name: "__Host-kc-login" });
  const urls: string[] = [];
  page.on("request", (r) => { if (r.isNavigationRequest()) urls.push(r.url()); });
  await page.locator("#username").fill(user.username);
  await page.locator("#password").fill(user.password);
  await page.locator("#kc-login").click();
  // Keycloak's form again (prompt=login: password asked again even though Keycloak knows the user now)
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(page.locator("#password")).toBeVisible();
  expect(urls.some((u) => u.includes("prompt=login"))).toBe(true);
  expect((await context.cookies()).map((c) => c.name)).not.toContain("__Host-kc-session");
  expect((await page.request.get("/api/web/me")).status()).toBe(401);
  for (const u of [...urls, page.url()]) expect(new URL(u).search, u).not.toMatch(/[?&](access_token|id_token|refresh_token|token)=/);
  const stored = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
  expect(stored).not.toMatch(/eyJ[\w-]+\.[\w-]+/);
});
