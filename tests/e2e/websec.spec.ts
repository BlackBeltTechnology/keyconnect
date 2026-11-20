// WP-websec L3 (spec web-security), once per theme project, against the real stack: device revoke from the web
// client with real desktop sessions (10.59 F310), strict CSP and no `style` attribute on every page (10.60 F311),
// a lost login cookie at the callback (10.66 X317). Each test that needs its own devices makes its own user.
import { execFileSync } from "node:child_process";
import { createHash, createHmac, randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";
import type { Browser, Page } from "@playwright/test";
import { expect, resetSigninLimit, signInAs, test } from "./fixtures";
import { GROUP, REALM } from "./global-setup";
import { PAGES } from "./web-api";

const BASE = process.env.KC_BASE_URL ?? `http://localhost:${process.env.KEYCONNECT_HTTP_PORT ?? 8480}`;
const KC = process.env.KC_KEYCLOAK_ADMIN_URL ?? "http://127.0.0.1:18081/auth";
const ISSUER = `${BASE}/auth/realms/${REALM}`;
const LOOPBACK = "http://127.0.0.1:53682/callback";
const APP = { "X-KeyConnect-App": "1.0.0" };
const GW = (() => { const u = new URL(BASE); return `${u.protocol}//gateway.${u.host}`; })(); // Chromium resolves *.localhost
const ROOT = new URL("../../", import.meta.url);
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

/** Clears every admin, grants `n` new ones in order (tests/integration/websec_seats.py); returns the last one. */
function admins(n: number): User {
  const out = execFileSync("uv", ["run", "python", "tests/integration/websec_seats.py", String(n)], { cwd: ROOT, encoding: "utf8" });
  return JSON.parse(out.trim().split("\n").pop()!);
}

/** RFC 6238 (SHA-1, 6 digits, 30 s) keyed with Keycloak's raw `totpSecret`. */
function totp(secret: string): string {
  const msg = Buffer.alloc(8);
  msg.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)));
  const mac = createHmac("sha1", secret).update(msg).digest();
  const o = mac[mac.length - 1] & 0x0f;
  return String((mac.readUInt32BE(o) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

/** Opens the gateway host: the gate sends the admin to Keycloak (password, then second-factor enrolment). */
async function gateSignIn(page: Page, user: User, path = "/ui/") {
  await resetSigninLimit();
  await page.goto(`${GW}${path}`);
  await page.locator("#username").fill(user.username);
  await page.locator("#password").fill(user.password);
  await page.locator("#kc-login").click();
  const secret = await page.locator("input[name=totpSecret]").inputValue();
  await page.locator("#totp").fill(totp(secret));
  await page.locator("#userLabel").fill("phone");
  await page.locator("#saveTOTPBtn").click();
  await page.waitForURL((u) => u.host === new URL(GW).host);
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

test.describe("gateway host (LiteLLM admin seats are global: light project only)", () => {
  test.beforeEach(({}, info) => test.skip(info.project.name !== "light", "admin seats are shared by the whole stack"));

  test("F104 6th admin by grant time: gateway says seats are full, the web client still offers All groups", async ({ page }) => {
    test.setTimeout(180_000);
    const sixth = admins(6);
    await gateSignIn(page, sixth);
    await expect(page.locator("body")).toContainText("LiteLLM admin seats are full");
    await resetSigninLimit();
    // Keycloak's auth_time has whole seconds: a gate sign-in less than a second before the web login cannot be told
    // from a password entered for it (the passkey offer); a person never gets there that fast
    await page.waitForTimeout(2_000);
    await page.goto(`${BASE}/metrics`); // silent sign-in through the gate's Keycloak session: no passkey offer
    await expect(page.locator("main h1")).toBeVisible();
    await expect(page.locator('[data-action="metrics-scope"]').filter({ hasText: "All groups" })).toHaveCount(1);
  });

  test("F105 LiteLLM admin site: KeyConnect logo light then dark, KeyConnect favicon, web client unchanged", async ({ page }) => {
    test.setTimeout(180_000);
    // straight into LiteLLM's own SSO (silent after the gate sign-in): opening /ui/ first races the UI's own
    // client-side redirect to /ui/login, which aborts any goto
    await gateSignIn(page, admins(1), "/sso/key/generate");
    await page.waitForURL((u) => u.pathname.startsWith("/ui"));
    const brand = (f: string) => readFileSync(new URL(`ops/brand/${f}`, ROOT));
    const bytes = async (src: string) => Buffer.from(await (await page.request.get(new URL(src, GW).href)).body());
    for (const [scheme, asset] of [["light", "logo-light.png"], ["dark", "logo-dark.png"]] as const) {
      // LiteLLM's next-themes switches on a `dark` class from its own toggle (localStorage "theme"), not on
      // prefers-color-scheme alone: set both, as a user with that OS scheme who picked it in LiteLLM would
      await page.emulateMedia({ colorScheme: scheme });
      await page.evaluate((s) => localStorage.setItem("theme", s), scheme);
      await page.reload();
      const logo = page.locator(`img[src*="get_image"]:visible`).first();
      await expect(logo).toBeVisible();
      expect((await bytes((await logo.getAttribute("src"))!)).equals(brand(asset)), scheme).toBe(true);
    }
    // the static Next.js icon link comes first; LiteLLM's /get_favicon is declared last, and the last one wins
    const icon = await page.locator("link[rel~=icon]").last().getAttribute("href");
    expect((await bytes(icon!)).equals(brand("favicon.ico"))).toBe(true);
    await page.goto(`${BASE}/metrics`); // silent sign-in through the gate's Keycloak session: no passkey offer
    await expect(page.locator("main h1")).toBeVisible();
    await expect(page.locator('link[href*="get_favicon"], img[src*="get_image"]')).toHaveCount(0); // no LiteLLM branding leaks in
  });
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
