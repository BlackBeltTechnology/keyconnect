// L3 F422 (11.45): every Keycloak page the realm can show renders with the KeyConnect layout and components
// (ops/keycloak/theme/keyconnect). Realm `kc-pages` mirrors the keyconnect realm's login options (reset password,
// remember me, email login, OTP, WebAuthn as the other second factor, required actions) and adds what reaches the
// remaining pages: terms enabled, a reset-credentials flow without the email step (no SMTP in the test stack), a
// front-channel-logout client and an out-of-band client. Users are recreated per project. Each page: KeyConnect card,
// no icon font or PatternFly class, every control with KeyConnect classes, no inline script/style/handler, axe clean,
// and a full-page screenshot (attached and written to the test output dir).
import type { Page, TestInfo } from "@playwright/test";
import { expect, expectAccessible, test } from "./fixtures";
import { admin, type Api, ensureRealm, PASSWORD, recreateUser, totp } from "./keycloak-admin";

const REALM = "kc-pages";
const BASE = process.env.KC_BASE_URL ?? "http://localhost:8480";
// Sign-ins land on a page without script (Keycloak's discovery document): a real app (the account console) would
// navigate on its own and race the next step. Playwright routes do not see Keycloak's redirects, so no stub.
const LANDING = `${BASE}/auth/realms/${REALM}/.well-known/openid-configuration`;
const LOGIN = `/auth/realms/${REALM}/protocol/openid-connect/auth?` + new URLSearchParams({ client_id: "pages-app", response_type: "code", scope: "openid", redirect_uri: LANDING });
const OTP = "kc-pages-otp-secret-0123456789";
const OTP2 = "kc-pages-otp-secret-second-0001";
const otpCredential = (secret: string, label: string) => ({
  type: "otp", userLabel: label, secretData: JSON.stringify({ value: secret }),
  credentialData: JSON.stringify({ subType: "totp", digits: 6, period: 30, algorithm: "HmacSHA1", counter: 0 }),
});
test.setTimeout(180_000); // many pages per test, each with axe

const user = (base: string, info: TestInfo) => `${base}-${info.project.name}@example.com`;

async function setRequirement(api: Api, flow: string, provider: string, requirement: string) {
  const execs = await (await api("GET", `/${REALM}/authentication/flows/${encodeURIComponent(flow)}/executions`)).json();
  const e = execs.find((x: { providerId?: string }) => x.providerId === provider);
  if (!e) throw new Error(`${provider} not in ${flow}: ${execs.map((x: { providerId?: string }) => x.providerId)}`);
  const r = await api("PUT", `/${REALM}/authentication/flows/${encodeURIComponent(flow)}/executions`, { ...e, requirement });
  if (!r.ok) throw new Error(`requirement ${provider}: ${r.status}`);
}

async function ensureClient(api: Api, body: Record<string, unknown>) {
  const rep: Record<string, unknown> = { protocol: "openid-connect", publicClient: true, standardFlowEnabled: true, ...body };
  for (let attempt = 0; attempt < 5; attempt++) { // the projects set the realm up in parallel
    const [found] = await (await api("GET", `/${REALM}/clients?clientId=${body.clientId}`)).json();
    const same = found && JSON.stringify(found.redirectUris) === JSON.stringify(rep.redirectUris) &&
      Object.entries((rep.attributes as Record<string, string>) ?? {}).every(([k, v]) => found.attributes?.[k] === v);
    if (same) return;
    const r = found ? await api("PUT", `/${REALM}/clients/${found.id}`, { ...found, ...rep }) : await api("POST", `/${REALM}/clients`, rep);
    if (r.ok) return;
    if (![409, 500].includes(r.status)) throw new Error(`client ${body.clientId}: ${r.status} ${await r.text()}`);
    await new Promise((done) => setTimeout(done, 200 + Math.random() * 800)); // another project's write won
  }
  throw new Error(`client ${body.clientId}: not set up`);
}

test.beforeAll(async ({}, info) => {
  const api = await admin();
  await ensureRealm(api, REALM);
  // terms are off by default in Keycloak; an admin may enable them
  const terms = await (await api("GET", `/${REALM}/authentication/required-actions/TERMS_AND_CONDITIONS`)).json();
  await api("PUT", `/${REALM}/authentication/required-actions/TERMS_AND_CONDITIONS`, { ...terms, enabled: true });
  // OTP or a security key as the second factor (the keyconnect realm's step-up offers both)
  await setRequirement(api, "browser", "webauthn-authenticator", "ALTERNATIVE");
  // reset credentials without the email step (the test stack has no SMTP): choose user, new password, reset OTP
  const copy = await api("POST", `/${REALM}/authentication/flows/reset%20credentials/copy`, { newName: "pages reset" });
  if (![201, 409].includes(copy.status)) throw new Error(`copy reset flow: ${copy.status}`);
  await setRequirement(api, "pages reset", "reset-credential-email", "DISABLED");
  const resetOtp = (await (await api("GET", `/${REALM}/authentication/flows/pages%20reset/executions`)).json()).find((x: { providerId?: string }) => x.providerId === "reset-otp");
  // Keycloak removes every OTP by default; "Remove one" asks which one (login-reset-otp)
  const otpConfig = { alias: "pages-reset-otp", config: { action_on_otp_reset_flag: "Remove one" } };
  const r = resetOtp.authenticationConfig
    ? await api("PUT", `/${REALM}/authentication/config/${resetOtp.authenticationConfig}`, { id: resetOtp.authenticationConfig, ...otpConfig })
    : await api("POST", `/${REALM}/authentication/executions/${resetOtp.id}/config`, otpConfig);
  if (!r.ok && r.status !== 409) throw new Error(`reset-otp config: ${r.status} ${await r.text()}`); // 409: another project
  const realm = await (await api("GET", `/${REALM}`)).json();
  await api("PUT", `/${REALM}`, { ...realm, resetCredentialsFlow: "pages reset" });
  await ensureClient(api, {
    clientId: "pages-fc", redirectUris: [LANDING], frontchannelLogout: true, attributes: { "frontchannel.logout.url": LANDING },
  });
  await ensureClient(api, { clientId: "pages-app", redirectUris: [LANDING] });
  await ensureClient(api, { clientId: "pages-oob", redirectUris: ["urn:ietf:wg:oauth:2.0:oob"] });

  const p = (b: string) => user(b, info);
  await recreateUser(api, p("plain"), {}, REALM);
  await recreateUser(api, p("otp"), { credentials: [otpCredential(OTP, "Phone")] }, REALM);
  await recreateUser(api, p("pw"), { requiredActions: ["UPDATE_PASSWORD"] }, REALM);
  await recreateUser(api, p("profile"), { requiredActions: ["UPDATE_PROFILE"], firstName: "", lastName: "" }, REALM);
  await recreateUser(api, p("verify"), { requiredActions: ["VERIFY_EMAIL"], emailVerified: false }, REALM);
  await recreateUser(api, p("terms"), { requiredActions: ["TERMS_AND_CONDITIONS"] }, REALM);
  await recreateUser(api, p("totp"), { requiredActions: ["CONFIGURE_TOTP"] }, REALM);
  await recreateUser(api, p("key"), { requiredActions: ["webauthn-register"], credentials: [otpCredential(OTP, "Phone")] }, REALM);
  await recreateUser(api, p("reset"), { credentials: [otpCredential(OTP, "Phone"), otpCredential(OTP2, "Tablet")] }, REALM);
});

/** The page shows the KeyConnect layout and only KeyConnect components; screenshot attached. */
async function check(page: Page, info: TestInfo, name: string, title: string | RegExp) {
  // Keycloak's authChecker.js compares the auth-session cookie 1 s after load and may reload the page once
  await page.waitForLoadState("load");
  await page.waitForTimeout(1_200);
  await page.waitForLoadState("load");
  await expect(page.locator("#kc-page-title")).toHaveText(title);
  await expect(page.locator(".lg-brand")).toBeVisible();
  await expect(page.locator(".lg-card")).toBeVisible();
  await expect(page.locator("#kc-theme")).toBeVisible(); // login.js ran
  expect(await page.locator('i[class*="fa"], [class*="pf-"], [class*="pficon"], i').count(), `${name}: icon font or PatternFly`).toBe(0);
  const offenders = await page.evaluate(() => {
    const out: string[] = [];
    for (const el of document.querySelectorAll<HTMLElement>("button, input, select, textarea")) {
      const e = el as HTMLInputElement;
      if (e.type === "hidden") continue;
      const c = e.classList;
      const ok =
        e.tagName === "BUTTON" || e.type === "submit" || e.type === "button" ? c.contains("btn") || c.contains("lp-linkbtn")
        : e.type === "checkbox" || e.type === "radio" ? !!e.closest("label.lg-check, label.radio-card")
        : e.tagName === "TEXTAREA" ? c.contains("textarea")
        : e.tagName === "SELECT" ? c.contains("select")
        : c.contains("input");
      if (!ok) out.push(e.outerHTML.slice(0, 160));
    }
    for (const el of document.querySelectorAll("*")) {
      if (el.hasAttribute("style")) out.push(`style on ${el.tagName}`);
      for (const a of el.attributes) if (a.name.startsWith("on")) out.push(`${a.name} on ${el.tagName}`);
    }
    // the one inline script allowed is Keycloak's own history.replaceState after a POST (server-injected, not the theme)
    for (const sc of document.querySelectorAll("script:not([src])")) if (!/^\s*if \(typeof history\.replaceState === 'function'\)/.test(sc.textContent ?? "")) out.push("inline script");
    if (!document.querySelector('link[href$="/styles/components.css"]')) out.push("KeyConnect styles missing");
    return out;
  });
  expect(offenders, `${name}: controls without KeyConnect classes, inline style or script`).toEqual([]);
  await expectAccessible(page);
  const path = info.outputPath(`${name}.png`);
  await page.screenshot({ path, fullPage: true });
  await info.attach(name, { path, contentType: "image/png" });
}

async function password(page: Page, username: string, pw = PASSWORD) {
  await page.locator("#username").fill(username);
  await page.locator("#password").fill(pw);
  await page.locator("#kc-login").click();
}

async function code(page: Page, secret = OTP) {
  await page.waitForLoadState("load");
  await page.locator("#otp").fill(totp(secret));
  await page.locator("#kc-login").click();
}

/** Opens a Keycloak page and waits for it (not for the first load event, which a quick reload may abort). */
async function open(page: Page, url: string) {
  await page.goto(url, { waitUntil: "commit" }).catch((e) => { if (!String(e).includes("ERR_ABORTED")) throw e; });
  await page.locator("#kc-page-title").waitFor();
}

const landed = (u: URL) => u.href.startsWith(LANDING);

test("sign-in, reset password, two-step code, page expired and error pages (11.45)", async ({ page }, info) => {
  await page.goto(LOGIN);
  await check(page, info, "login", "Sign in");
  await page.getByRole("link", { name: "Forgot password?" }).click();
  await check(page, info, "login-reset-password", "Reset your password");

  await page.goto(LOGIN);
  const stale = await page.locator("#kc-form-login").getAttribute("action");
  await password(page, user("otp", info));
  await check(page, info, "login-otp", "Two-step verification");
  await page.goto(stale!); // the sign-in step again after the flow moved on (back button)
  await check(page, info, "login-page-expired", "This page has expired");
  await page.getByRole("link", { name: "Continue signing in" }).click();
  await expect(page.locator("#otp")).toBeVisible();

  await page.goto(`/auth/realms/${REALM}/protocol/openid-connect/auth?client_id=account-console&response_type=code&scope=openid&redirect_uri=https%3A%2F%2Fevil.example%2F`);
  await check(page, info, "error", "Something went wrong");
});

test("required actions: update password, update profile, verify email, terms, set up OTP (11.45)", async ({ page }, info) => {
  const cases: [string, string, string][] = [
    ["pw", "login-update-password", "Update password"],
    ["profile", "login-update-profile", "Update your details"],
    ["terms", "terms", "Terms and Conditions"],
    ["totp", "login-config-totp", "Set up two-step verification"],
  ];
  for (const [who, name, title] of cases) {
    await page.context().clearCookies();
    await page.goto(LOGIN);
    await password(page, user(who, info));
    await check(page, info, name, title);
  }
  await page.getByRole("link", { name: "Unable to scan?" }).click();
  await check(page, info, "login-config-totp-manual", "Set up two-step verification");
  await page.getByRole("link", { name: "Scan barcode?" }).click();
  await expect(page.locator("#kc-totp-secret-qr-code")).toBeVisible();

  // verify email: the test stack has no SMTP, so the first challenge fails on the (themed) error page; Keycloak
  // remembers it tried, and the required action shown again is the verify-email page
  await page.context().clearCookies();
  await page.goto(LOGIN);
  const tab = new URL((await page.locator("#kc-form-login").getAttribute("action"))!).searchParams.get("tab_id")!;
  await password(page, user("verify", info));
  await check(page, info, "error-email-not-sent", "Something went wrong");
  await page.goto(`/auth/realms/${REALM}/login-actions/required-action?execution=VERIFY_EMAIL&client_id=pages-app&tab_id=${tab}`);
  await check(page, info, "login-verify-email", "Email verification");

  // the update-password form works end to end (eye button, Keycloak's field names)
  await page.context().clearCookies();
  await page.goto(LOGIN);
  await password(page, user("pw", info));
  await page.getByLabel("New Password").fill("pages-new-password-1");
  await page.getByLabel("Confirm password").fill("pages-new-password-1");
  await page.waitForLoadState("load"); // login.js (module) attaches the eye button
  await page.getByRole("button", { name: "Show password" }).first().click();
  await expect(page.getByLabel("New Password")).toHaveAttribute("type", "text");
  await page.getByRole("button", { name: "Save password" }).click();
  await page.waitForURL(landed);
});

test("security key: register, choose another way, security key sign-in and its error page (11.45)", async ({ page }, info) => {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  const { authenticatorId } = await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: { protocol: "ctap2", transport: "usb", hasResidentKey: false, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true },
  });
  await page.goto(LOGIN);
  await password(page, user("key", info));
  await code(page);
  await check(page, info, "webauthn-register", "Passkey Registration");
  await page.getByRole("button", { name: "Register" }).click(); // virtual authenticator; label prompt dismissed
  await page.waitForURL(landed);

  await page.context().clearCookies();
  await page.goto(LOGIN);
  await password(page, user("key", info));
  await page.locator("#try-another-way").click();
  await check(page, info, "select-authenticator", "Select login method");
  await page.getByRole("button", { name: /Passkey/ }).click();
  await check(page, info, "webauthn-authenticate", "Passkey login");
  await cdp.send("WebAuthn.removeVirtualAuthenticator", { authenticatorId });
  // what js/webauthnAuthenticate.js posts when the browser call fails (a missing key only fails after its timeout)
  await page.evaluate(() => {
    (document.getElementById("error") as HTMLInputElement).value = "NotAllowedError: The operation either timed out or was not allowed.";
    (document.getElementById("webauth") as HTMLFormElement).submit();
  });
  await check(page, info, "webauthn-error", "Passkey Error");
  await expect(page.locator("#kc-try-again")).toBeVisible();
});

test("reset password flow: choose user, new password, remove an authenticator (11.45)", async ({ page }, info) => {
  await page.goto(LOGIN);
  await page.getByRole("link", { name: "Forgot password?" }).click();
  await page.locator("#username").fill(user("reset", info));
  await page.getByRole("button", { name: "Send reset link" }).click();
  await check(page, info, "login-reset-otp", "Remove an authenticator");
  await page.getByLabel("Tablet").check();
  await page.getByRole("button", { name: "Submit" }).click();
  const title = page.locator("#kc-page-title");
  await expect(title).toHaveText(/Update password|Set up two-step verification/);
  if ((await title.textContent())!.includes("two-step")) {
    const secret = await page.locator("input[name=totpSecret]").inputValue();
    await page.locator("#totp").fill(totp(secret));
    await page.locator("#userLabel").fill("Tablet 2");
    await page.locator("#saveTOTPBtn").click();
  }
  await check(page, info, "login-update-password-reset", "Update password");
  await page.getByLabel("New Password").fill("pages-reset-password-1");
  await page.getByLabel("Confirm password").fill("pages-reset-password-1");
  await page.getByRole("button", { name: "Save password" }).click();
  await page.waitForURL(landed);
});

test("sign out, front-channel logout, out-of-band code and delete credential pages (11.45)", async ({ page }, info) => {
  await page.goto(LOGIN);
  await password(page, user("plain", info));
  await page.waitForURL(landed);
  await open(page, `/auth/realms/${REALM}/protocol/openid-connect/logout`);
  await check(page, info, "logout-confirm", "Sign out");
  await page.locator("#kc-logout").click();
  await check(page, info, "info", "You are logged out");

  // a client with front-channel logout: Keycloak renders the logout frames page
  await page.goto(`/auth/realms/${REALM}/protocol/openid-connect/auth?` + new URLSearchParams({ client_id: "pages-fc", response_type: "code", scope: "openid", redirect_uri: LANDING }));
  await password(page, user("plain", info));
  await page.waitForURL(landed);
  await open(page, `/auth/realms/${REALM}/protocol/openid-connect/logout`);
  await page.locator("#kc-logout").click();
  await check(page, info, "frontchannel-logout", "Logging out");
  await expect(page.locator("iframe[hidden]")).toHaveCount(1);

  // out-of-band redirect: the code page (signed in through SSO)
  await page.goto(LOGIN);
  await password(page, user("plain", info));
  await page.waitForURL(landed);
  await open(page, `/auth/realms/${REALM}/protocol/openid-connect/auth?` + new URLSearchParams({ client_id: "pages-oob", response_type: "code", scope: "openid", redirect_uri: "urn:ietf:wg:oauth:2.0:oob" }));
  await check(page, info, "code", "Success code");

  // app-initiated credential removal (kc_action)
  const api = await admin();
  const [u] = await (await api("GET", `/${REALM}/users?exact=true&username=${user("otp", info)}`)).json();
  const [cred] = (await (await api("GET", `/${REALM}/users/${u.id}/credentials`)).json()).filter((c: { type: string }) => c.type === "otp");
  await page.context().clearCookies();
  await page.goto(LOGIN);
  await password(page, user("otp", info));
  await code(page);
  await page.waitForURL(landed);
  await open(page, `${LOGIN}&kc_action=delete_credential:${cred.id}`);
  await check(page, info, "delete-credential", /Delete Phone/);
});
