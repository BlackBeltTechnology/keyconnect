// Passkeys as the main sign-in (realm `keyconnect`, real stack, Chromium virtual authenticator over CDP).
// Keycloak's passkeys (passwordless WebAuthn policy, passkeys on): autofill in the email field and "Use a passkey" on
// the sign-in form; a passkey sign-in reaches level 2 (acr) on its own; level 1 is one check (never a code) and
// level 2 needs OTP or a passkey (asked by the admin gate once per period: second-check.spec.ts). After a fresh
// password sign-in the web client has Keycloak offer a passkey ("Add a passkey", skippable, once in 30 days). Admin parts on the gateway host: light project only (LiteLLM
// admin seats are stack-wide, tests/integration/websec_seats.py).
import { execFileSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import type { CDPSession, Page } from "@playwright/test";
import { expect, expectAccessible, passkeyOfferDue, resetRateLimits, skipPasskeyOffer, test } from "./fixtures";
import { GROUP, REALM } from "./global-setup";
import { admin, type Api, totp } from "./keycloak-admin";
import { place } from "./membership";

const BASE = process.env.KC_BASE_URL ?? `http://localhost:${process.env.KEYCONNECT_HTTP_PORT ?? 8480}`;
const ISSUER = `${BASE}/auth/realms/${REALM}`;
const GW = (() => { const u = new URL(BASE); return `${u.protocol}//gateway.${u.host}`; })(); // Chromium resolves *.localhost
const LOOPBACK = "http://127.0.0.1:53683/callback";
const ROOT = new URL("../../", import.meta.url);
const OTP = "kc-passkeys-otp-secret-0123456789";
const CSP = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; object-src 'none'";
type User = { username: string; password: string };

/** A platform passkey authenticator that verifies the user and answers at once. */
async function authenticator(page: Page): Promise<CDPSession> {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: { protocol: "ctap2", transport: "internal", hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true },
  });
  return cdp;
}

async function userId(api: Api, username: string): Promise<string> {
  const [u] = await (await api("GET", `/${REALM}/users?exact=true&username=${encodeURIComponent(username)}`)).json();
  return u.id;
}

async function credentialTypes(api: Api, username: string): Promise<string[]> {
  return (await (await api("GET", `/${REALM}/users/${await userId(api, username)}/credentials`)).json()).map((c: { type: string }) => c.type).sort();
}

/** A member of GROUP with a password only. */
async function newMember(api: Api): Promise<User> {
  const user = { username: `pk-${randomBytes(4).toString("hex")}`, password: randomBytes(12).toString("hex") };
  const made = await api("POST", `/${REALM}/users`, {
    username: user.username, email: `${user.username}@test.invalid`, firstName: "Pa", lastName: "Skey", enabled: true, emailVerified: true,
    credentials: [{ type: "password", value: user.password, temporary: false }],
  });
  expect(made.status).toBe(201);
  place(made.headers.get("location")!.split("/").pop()!, GROUP);
  return user;
}

/** Clears every admin and grants one new (seated) admin with a password only. */
function newAdmin(): User {
  const out = execFileSync("uv", ["run", "python", "tests/integration/websec_seats.py", "1"], { cwd: ROOT, encoding: "utf8" });
  return JSON.parse(out.trim().split("\n").pop()!);
}

async function password(page: Page, user: User) {
  await page.locator("#username").fill(user.username);
  await page.locator("#password").fill(user.password);
  await page.locator("#kc-login").click();
}

/** The web client's sign-in with a password, then Keycloak's passkey offer ("Add a passkey" page). */
async function toOffer(page: Page, user: User) {
  await resetRateLimits();
  await page.goto("/metrics");
  await password(page, user);
  await expect(page.locator("#kc-page-title")).toHaveText("Add a passkey");
  await page.waitForLoadState("load"); // js/webauthn-register.js (module) attaches the button
}

test("sign-in page: passkey autofill on the email field, a Use a passkey button and the favicon, no inline script under a strict CSP", async ({ page }) => {
  const violations: string[] = [];
  page.on("console", (m) => m.text().includes("Content Security Policy") && violations.push(m.text()));
  await page.route(/\/protocol\/openid-connect\/auth\?/, async (route) => {
    const res = await route.fetch();
    await route.fulfill({ response: res, headers: { ...res.headers(), "content-security-policy": CSP } });
  });
  await resetRateLimits();
  await page.goto("/metrics");
  await expect(page.locator("#username")).toHaveAttribute("autocomplete", "username webauthn");
  const button = page.getByRole("button", { name: "Use a passkey" });
  await expect(button).toBeVisible();
  await expect(button).toHaveClass(/\bbtn\b/);
  await expect(page.locator("#password")).toBeVisible(); // password stays the fallback, with the eye button
  await expect(page.getByRole("button", { name: "Show password" })).toBeVisible();
  expect(await page.locator("script:not([src])").count()).toBe(0);
  const icon = await page.locator('link[rel="icon"]').getAttribute("href"); // the KeyConnect favicon, not the base theme's
  expect(icon).toMatch(/\/login\/keyconnect\/img\/favicon\.ico$/);
  const ico = await page.request.get(new URL(icon!, page.url()).href);
  expect(ico.status()).toBe(200);
  expect((await ico.body()).subarray(0, 4).toString("hex")).toBe("00000100"); // ICO header
  await page.waitForLoadState("load");
  await expectAccessible(page);
  expect(violations).toEqual([]);
});

test("Add a passkey is offered after a password sign-in, can be skipped, and comes again 30 days later", async ({ page }) => {
  const api = await admin();
  const user = await newMember(api);
  await toOffer(page, user);
  await expect(page.getByRole("button", { name: "Add a passkey" })).toBeVisible();
  expect(await page.locator("script:not([src])").filter({ hasNotText: "history.replaceState" }).count()).toBe(0);
  await expectAccessible(page);
  await skipPasskeyOffer(page); // "Not now"
  await page.waitForURL((u) => u.pathname === "/metrics");
  await expect(page.locator("main h1")).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL(/\/auth\/realms\//);
  await resetRateLimits();
  await page.goto("/metrics");
  await password(page, user);
  await page.waitForURL((u) => u.pathname === "/metrics"); // straight in: "Not now" holds for 30 days
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL(/\/auth\/realms\//);
  await passkeyOfferDue(await userId(api, user.username));
  await toOffer(page, user); // offered again
  await page.getByRole("button", { name: "Not now" }).click();
  await page.waitForURL((u) => u.pathname === "/metrics");
  expect(await credentialTypes(api, user.username)).toEqual(["password"]);
});

test.describe("passkey sign-in and the admin gate (light project only)", { tag: "@stack-state" }, () => {
  test.beforeEach(({}, info) => test.skip(info.project.name !== "light", "admin seats are shared by the whole stack"));
  test.setTimeout(180_000);

  test("register a passkey after a password sign-in, then passkey only: acr 2 in the desktop app's sign-in and the admin gate accepts", async ({ page }) => {
    const api = await admin();
    const user = newAdmin();
    await authenticator(page);
    await toOffer(page, user);
    await page.getByRole("button", { name: "Add a passkey" }).click();
    await page.waitForURL((u) => u.pathname === "/metrics");
    expect(await credentialTypes(api, user.username)).toEqual(["password", "webauthn-passwordless"]);

    // the desktop app's sign-in (system browser, loopback, PKCE) asking for level 2: passkey only, no password, no code
    await page.context().clearCookies();
    const verifier = randomBytes(32).toString("base64url");
    const q = new URLSearchParams({
      response_type: "code", client_id: "kc-desktop", redirect_uri: LOOPBACK, scope: "openid", state: "s", acr_values: "mfa",
      code_challenge: createHash("sha256").update(verifier).digest("base64url"), code_challenge_method: "S256",
    });
    const pages: string[] = [];
    page.on("framenavigated", (f) => f === page.mainFrame() && pages.push(f.url()));
    // autofill (conditional UI): the virtual authenticator picks the passkey offered in the email field at once
    const back = page.waitForRequest((r) => r.url().startsWith(LOOPBACK)); // nothing listens; the URL is enough
    await page.goto(`${ISSUER}/protocol/openid-connect/auth?${q}`, { waitUntil: "commit" });
    const code = new URL((await back).url()).searchParams.get("code") ?? "";
    expect(pages.filter((u) => u.includes("/login-actions/"))).toEqual([]); // no OTP, password or other page
    const tok = await fetch(`${ISSUER}/protocol/openid-connect/token`, {
      method: "POST",
      body: new URLSearchParams({ grant_type: "authorization_code", client_id: "kc-desktop", code, redirect_uri: LOOPBACK, code_verifier: verifier }),
    });
    expect(tok.status).toBe(200);
    const id = JSON.parse(Buffer.from((await tok.json()).id_token.split(".")[1], "base64url").toString());
    expect(id.acr).toBe("mfa"); // level 2 of acr.loa.map {"pwd": 1, "mfa": 2}

    // the admin gate: passkey only, this time with the "Use a passkey" button (a browser without autofill for
    // passkeys). A browser the gate does not know asks for one check first; with no second check recorded yet
    // Keycloak may ask for the passkey once more (8.3, second-check.spec.ts), never a password or a code
    await page.context().clearCookies();
    await page.addInitScript(() => { PublicKeyCredential.isConditionalMediationAvailable = async () => false; });
    await resetRateLimits();
    await page.goto(`${GW}/ui/`);
    await page.waitForLoadState("load");
    await page.getByRole("button", { name: "Use a passkey" }).click();
    const onAdminSite = (u: URL) => u.host === new URL(GW).host && !u.pathname.startsWith("/api/");
    const again = page.getByRole("button", { name: "Sign in with Passkey" });
    await Promise.race([page.waitForURL(onAdminSite), again.waitFor()]);
    if (await again.isVisible()) await again.click();
    await page.waitForURL(onAdminSite);
    await expect(page.locator("body")).not.toContainText("two-step verification");
  });

  test("password and OTP still pass the admin gate", async ({ page }) => {
    const api = await admin();
    const user = newAdmin();
    const uid = await userId(api, user.username);
    const rep = await (await api("GET", `/${REALM}/users/${uid}`)).json();
    expect((await api("PUT", `/${REALM}/users/${uid}`, {
      ...rep,
      credentials: [{ type: "otp", userLabel: "Phone", secretData: JSON.stringify({ value: OTP }), credentialData: JSON.stringify({ subType: "totp", digits: 6, period: 30, algorithm: "HmacSHA1", counter: 0 }) }],
    })).status).toBe(204);
    expect(await credentialTypes(api, user.username)).toEqual(["otp", "password"]);
    await resetRateLimits();
    await page.goto(`${GW}/ui/`);
    await password(page, user);
    await page.locator("#otp").fill(totp(OTP));
    await page.getByRole("button", { name: "Verify and sign in" }).click();
    await page.waitForURL((u) => u.host === new URL(GW).host);
    await expect(page.locator("body")).not.toContainText("two-step verification");
  });

  test("a password alone does not pass the admin gate: an admin without a second factor must set up an authenticator app", async ({ page }) => {
    const user = newAdmin();
    await resetRateLimits();
    await page.goto(`${GW}/ui/`);
    await password(page, user);
    await page.waitForLoadState("load");
    expect(new URL(page.url()).host).not.toBe(new URL(GW).host);
    await expect(page.locator("#kc-page-title")).toHaveText("Set up two-step verification"); // Keycloak's CONFIGURE_TOTP
  });
});
