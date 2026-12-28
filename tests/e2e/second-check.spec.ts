// Sign-in checks (group-admins-and-admin-plugin 8.3, real stack, light project only: admin seats and the test clock
// are stack-wide). One check signs anyone in (a passkey or a password); members never see a code. Realm admins confirm
// a second check (an authenticator code or a passkey) on the LiteLLM admin host at most once per
// KEYCONNECT_ADMIN_CHECK_DAYS (30): KeyConnect records it, so a new browser within the period asks for no code, and
// after 31 days (test clock) one code again. The authenticator entry names the install. Chromium virtual authenticator
// over CDP for passkeys; TOTP codes from keycloak-admin.ts.
import { execFileSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { connect } from "node:net";
import type { Browser, CDPSession, Page } from "@playwright/test";
import { expect, resetSigninLimit, test } from "./fixtures";
import { GROUP, REALM } from "./global-setup";
import { admin, type Api, totp } from "./keycloak-admin";
import { place } from "./membership";

const BASE = process.env.KC_BASE_URL ?? `http://localhost:${process.env.KEYCONNECT_HTTP_PORT ?? 8480}`;
const GW = (() => { const u = new URL(BASE); return `${u.protocol}//gateway.${u.host}`; })(); // Chromium resolves *.localhost
const ROOT = new URL("../../", import.meta.url);
const OTP = "kc-second-check-otp-secret-01234";
const DAY_MS = 86_400_000;
type User = { username: string; password: string };

/** redis-kc on the test port: one command (RESP), the integer answer. */
function redis(...args: string[]): Promise<string> {
  const cmd = `*${args.length}\r\n${args.map((a) => `$${Buffer.byteLength(a)}\r\n${a}\r\n`).join("")}`;
  return new Promise((resolve, reject) => {
    const s = connect(Number(process.env.KC_PORT_REDIS_KC ?? 16379), "127.0.0.1", () => s.write(cmd));
    s.once("data", (d) => { s.end(); resolve(d.toString()); });
    s.once("error", reject);
  });
}
/** Moves KeyConnect's test clock (KEYCONNECT_TEST_CLOCK=1); Keycloak keeps real time. */
const advanceClock = (ms: number) => redis("INCRBY", "kc:test:clock_offset_ms", String(ms));
const resetClock = () => redis("DEL", "kc:test:clock_offset_ms");

/** Clears every admin and grants one new (seated) admin with a password only. */
function newAdmin(): User {
  const out = execFileSync("uv", ["run", "python", "tests/integration/websec_seats.py", "1"], { cwd: ROOT, encoding: "utf8" });
  return JSON.parse(out.trim().split("\n").pop()!);
}

async function userId(api: Api, username: string): Promise<string> {
  const [u] = await (await api("GET", `/${REALM}/users?exact=true&username=${encodeURIComponent(username)}`)).json();
  return u.id;
}

async function addOtp(api: Api, username: string) {
  const uid = await userId(api, username);
  const rep = await (await api("GET", `/${REALM}/users/${uid}`)).json();
  const otp = { type: "otp", userLabel: "Phone", secretData: JSON.stringify({ value: OTP }), credentialData: JSON.stringify({ subType: "totp", digits: 6, period: 30, algorithm: "HmacSHA1", counter: 0 }) };
  expect((await api("PUT", `/${REALM}/users/${uid}`, { ...rep, credentials: [otp] })).status).toBe(204);
}

async function password(page: Page, user: User) {
  await page.locator("#username").fill(user.username);
  await page.locator("#password").fill(user.password);
  await page.locator("#kc-login").click();
}

/** Every Keycloak page title the browser showed (`#kc-page-title`). */
function titles(page: Page): string[] {
  const seen: string[] = [];
  page.on("load", async () => { const t = await page.locator("#kc-page-title").textContent({ timeout: 2000 }).catch(() => null); if (t) seen.push(t.trim()); });
  return seen;
}

/** On the admin host past the gate's own sign-in routes (its callback is on the admin host too). */
const onAdminSite = (u: URL) => u.host === new URL(GW).host && !u.pathname.startsWith("/api/");

async function adminSiteOpens(page: Page) {
  await page.waitForURL(onAdminSite, { timeout: 60_000 });
  await expect(page.locator("#otp")).toHaveCount(0);
}

/** The admin host in a fresh browser (no Keycloak session, no KeyConnect cookies): password first. */
async function gateInNewBrowser(browser: Browser, user: User) {
  const context = await browser.newContext({ baseURL: BASE });
  const page = await context.newPage();
  const seen = titles(page);
  await resetSigninLimit();
  await page.goto(`${GW}/ui/`);
  await password(page, user);
  return { context, page, seen };
}

let lastStep = 0;
/** A code Keycloak has not seen yet: codes are single use, so wait for the next 30 s step after the last one used. */
async function freshCode(): Promise<string> {
  while (Math.floor(Date.now() / 30_000) <= lastStep) await new Promise((r) => setTimeout(r, 1000));
  lastStep = Math.floor(Date.now() / 30_000);
  return totp(OTP);
}

test.describe("sign-in checks (light project only)", { tag: "@stack-state" }, () => {
  test.beforeEach(({}, info) => test.skip(info.project.name !== "light", "admin seats and the test clock are shared by the whole stack"));
  test.setTimeout(240_000);
  test.afterEach(async () => { await resetClock(); });

  test("a member signs in with a password and never sees a code page, even with an authenticator app set up", async ({ page }) => {
    const api = await admin();
    const user = { username: `sc-${randomBytes(4).toString("hex")}`, password: randomBytes(12).toString("hex") };
    const made = await api("POST", `/${REALM}/users`, {
      username: user.username, email: `${user.username}@test.invalid`, firstName: "Ma", lastName: "Ria", enabled: true, emailVerified: true,
      credentials: [{ type: "password", value: user.password, temporary: false }],
    });
    expect(made.status).toBe(201);
    place(made.headers.get("location")!.split("/").pop()!, GROUP);
    await addOtp(api, user.username);
    const seen = titles(page);
    await resetSigninLimit();
    await page.goto("/metrics");
    await password(page, user);
    // no code; and no passkey offer either (Keycloak would ask for the code before adding a credential)
    await page.waitForURL((u) => u.pathname === "/metrics");
    await expect(page.locator("main h1")).toBeVisible();
    expect(seen).not.toContain("Two-step verification");
  });

  test("an admin enters one code, then none in a new browser within the period, and one again after 31 days", async ({ browser }) => {
    const api = await admin();
    const user = newAdmin();
    await addOtp(api, user.username);

    const first = await gateInNewBrowser(browser, user);
    await expect(first.page.locator("#kc-page-title")).toHaveText("Two-step verification");
    await first.page.locator("#otp").fill(await freshCode());
    await first.page.getByRole("button", { name: "Verify and sign in" }).click();
    await adminSiteOpens(first.page);
    await first.context.close();

    await advanceClock(10 * DAY_MS);
    const second = await gateInNewBrowser(browser, user); // another browser, 10 days later: no code
    await adminSiteOpens(second.page);
    expect(second.seen).not.toContain("Two-step verification");
    await second.context.close();

    await advanceClock(21 * DAY_MS); // 31 days after the code
    const third = await gateInNewBrowser(browser, user);
    await expect(third.page.locator("#kc-page-title")).toHaveText("Two-step verification");
    await third.page.locator("#otp").fill(await freshCode());
    await third.page.getByRole("button", { name: "Verify and sign in" }).click();
    await adminSiteOpens(third.page);
    await third.context.close();
  });

  test("an admin without a second check sets up an authenticator app named after the install, with one code", async ({ page }) => {
    const user = newAdmin();
    const seen = titles(page);
    await resetSigninLimit();
    await page.goto(`${GW}/ui/`);
    await password(page, user);
    await expect(page.locator("#kc-page-title")).toHaveText("Set up two-step verification");
    await page.locator("#mode-manual").click();
    await expect(page.locator("#kc-totp-issuer")).toHaveText(`KeyConnect (${new URL(BASE).hostname})`);
    const secret = await page.locator("input[name=totpSecret]").inputValue();
    await page.locator("#totp").fill(totp(secret));
    await page.getByRole("button", { name: "Verify and finish setup" }).click();
    await adminSiteOpens(page);
    expect(seen).not.toContain("Two-step verification"); // setup asked one code, then no code page
  });

  test("an admin with a passkey is never asked for a password or a code on the admin site", async ({ page }) => {
    const api = await admin();
    const user = newAdmin();
    const cdp: CDPSession = await page.context().newCDPSession(page);
    await cdp.send("WebAuthn.enable");
    await cdp.send("WebAuthn.addVirtualAuthenticator", {
      options: { protocol: "ctap2", transport: "internal", hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true },
    });
    await resetSigninLimit();
    await page.goto("/metrics"); // web client password sign-in, then Keycloak's passkey offer
    await password(page, user);
    await expect(page.locator("#kc-page-title")).toHaveText("Add a passkey");
    await page.waitForLoadState("load");
    await page.getByRole("button", { name: "Add a passkey" }).click();
    await page.waitForURL((u) => u.pathname === "/metrics");
    const types = (await (await api("GET", `/${REALM}/users/${await userId(api, user.username)}/credentials`)).json()).map((c: { type: string }) => c.type).sort();
    expect(types).toEqual(["password", "webauthn-passwordless"]);

    // a browser the gate does not know: one check (the passkey), then, as no second check is recorded yet, Keycloak may
    // ask for the passkey once more; never a password or a code
    await page.context().clearCookies();
    await page.addInitScript(() => { PublicKeyCredential.isConditionalMediationAvailable = async () => false; });
    const seen = titles(page);
    await resetSigninLimit();
    await page.goto(`${GW}/ui/`);
    await page.waitForLoadState("load");
    await page.getByRole("button", { name: "Use a passkey" }).click();
    const again = page.getByRole("button", { name: "Sign in with Passkey" });
    await Promise.race([page.waitForURL(onAdminSite, { timeout: 60_000 }), again.waitFor({ timeout: 60_000 })]);
    if (await again.isVisible()) await again.click();
    await adminSiteOpens(page);
    for (const t of ["Two-step verification", "Set up two-step verification"]) expect(seen).not.toContain(t);

    // 31 days later in the same browser (the gate knows it): Keycloak is asked for level 2 at once, and the passkey
    // alone is the second check: one touch, no other page
    await page.goto("about:blank"); // LiteLLM's page polls in the background; its requests would start sign-ins too
    await advanceClock(31 * DAY_MS);
    await page.context().clearCookies({ domain: new URL(BASE).hostname }); // the Keycloak session; the gate hint stays
    seen.length = 0;
    await resetSigninLimit();
    await page.goto(`${GW}/ui/`);
    await page.waitForLoadState("load");
    await page.getByRole("button", { name: "Use a passkey" }).click();
    await adminSiteOpens(page);
    for (const t of ["Two-step verification", "Set up two-step verification", "Passkey login"]) expect(seen).not.toContain(t);
    expect(await page.context().cookies(GW)).toEqual(expect.arrayContaining([expect.objectContaining({ name: "__Host-kc-gate" })]));
  });
});
