// The first visit of a new person (easy-first-sign-in D4, real Keycloak, Chromium virtual authenticator over CDP): invite
// link -> sign up -> "Add a passkey" without typing the new password again (the realm's `keyconnect registration` flow
// records level 1) -> signed in, in the group. Then a passkey-only sign-in; "Not now" lands signed in as well.
// KC_SHOTS=<dir>: a screenshot of every step.
import { randomBytes } from "node:crypto";
import { devices, type Browser, type Page } from "@playwright/test";
import { expect, expectAccessible, resetRateLimits, signInAs, test } from "./fixtures";
import { admin } from "./keycloak-admin";
import { membership } from "./membership";

test.setTimeout(120_000);

const shot = async (page: Page, name: string) => {
  if (process.env.KC_SHOTS) await page.screenshot({ path: `${process.env.KC_SHOTS}/${test.info().project.name}-${name}.png`, fullPage: true });
};

/** A new group with its group admin, who makes a one-person invite link; its path. */
async function invite(browser: Browser): Promise<{ group: string; link: string }> {
  const tag = randomBytes(4).toString("hex");
  const [group, lead] = [`signup-${tag}`, { username: `lead-${tag}@test.invalid`, password: randomBytes(12).toString("hex") }];
  const made = await (await admin())("POST", "/keyconnect/users", {
    username: lead.username, email: lead.username, firstName: "Ana", lastName: "Lead", enabled: true, emailVerified: true,
    credentials: [{ type: "password", value: lead.password, temporary: false }],
  });
  expect(made.status).toBe(201);
  const id = made.headers.get("location")!.split("/").pop()!;
  membership("user", id);
  membership("home", id, membership("group-ensure", group).group as string);
  membership("grant", id, "keyconnect-group-admin");
  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, lead);
  await page.goto("/group/members");
  await page.locator('[data-action="ga-invite"]').click();
  const link = new URL(await page.getByRole("dialog").locator("code").innerText()).pathname;
  await context.close();
  return { group, link };
}

/** Invite link -> Create account -> the filled sign-up form sent; ends on Keycloak's "Add a passkey". */
async function signUp(page: Page, link: string): Promise<string> {
  const email = `nora-${randomBytes(4).toString("hex")}@test.invalid`;
  const password = randomBytes(12).toString("hex");
  await resetRateLimits();
  await page.goto(link);
  await expect(page.getByRole("button", { name: "Create account" })).toBeVisible();
  await shot(page, "1-invite");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.locator("#kc-page-title")).toHaveText("Create your account");
  await expect(page.getByLabel("First name")).toBeVisible(); // not the raw attribute name
  await expect(page.locator("#username")).toHaveCount(0); // the email is the sign-in name
  await page.locator("#kc-register").click(); // nothing filled in
  await expect(page.locator("#kc-register-form")).toContainText("Fill in every field.");
  await expect(page.locator("body")).not.toContainText(/Please specify|Enter your email and password/);
  await page.locator("#email").fill(email);
  await page.locator("#firstName").fill("Nora");
  await page.locator("#lastName").fill("Park");
  await page.locator("#password").fill(password);
  await page.locator("#password-confirm").fill(password);
  await shot(page, "2-sign-up");
  await page.locator("#kc-register").click();
  await expect(page.locator("#kc-page-title")).toHaveText("Add a passkey"); // not "Sign in" with the password again
  await expect(page.locator("#password")).toHaveCount(0);
  await expect(page.locator("#logout-sessions")).toHaveCount(0); // a new person has no other devices
  await page.waitForLoadState("load"); // js/webauthn-register.js (module) attaches the button
  await shot(page, "3-add-a-passkey");
  await expectAccessible(page);
  return email;
}

/** The new person's first page: the desktop app, their next step. */
async function expectWelcome(page: Page, group: string) {
  await page.waitForURL((u) => u.pathname === "/download");
  await expect(page.getByText(`You're in ${group}. Next: get the desktop app.`)).toBeVisible();
  await expectAccessible(page);
  await expectInGroup(page, group);
}

async function expectInGroup(page: Page, group: string) {
  await expect(page.locator("main h1")).toBeVisible();
  expect((await (await page.request.get("/api/web/me")).json()).group.name).toBe(group);
}

async function credentials(username: string): Promise<{ type: string; userLabel?: string }[]> {
  const api = await admin();
  const [user] = await (await api("GET", `/keyconnect/users?exact=true&username=${username}`)).json();
  return (await api("GET", `/keyconnect/users/${user.id}/credentials`)).json();
}

test("invite link, sign up, add a passkey without the password again, in the group; then sign in with only the passkey", async ({ page, browser }) => {
  const { group, link } = await invite(browser);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: { protocol: "ctap2", transport: "internal", hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true },
  });
  // no autofill from the virtual authenticator: "Use a passkey" is clicked like a person does
  await page.addInitScript(() => { PublicKeyCredential.isConditionalMediationAvailable = async () => false; });
  const prompts: string[] = [];
  page.on("dialog", (d) => { prompts.push(d.message()); void d.dismiss(); });
  const username = await signUp(page, link);
  await page.getByRole("button", { name: "Add a passkey" }).click();
  await expectWelcome(page, group);
  expect(prompts).toEqual([]);
  await shot(page, "4-signed-in");
  const passkey = (await credentials(username)).find((c) => c.type === "webauthn-passwordless");
  expect(passkey?.userLabel).toMatch(/^Chrome on (macOS|Linux|Windows), \d+ \w+ \d{4}, \d\d:\d\d$/);

  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL(/\/auth\/realms\//);
  await page.waitForLoadState("load");
  await shot(page, "5-sign-in");
  await page.getByRole("button", { name: "Use a passkey" }).click();
  await page.waitForURL((u) => u.pathname === "/metrics"); // no password, no second offer
  await expectInGroup(page, group);
  await shot(page, "6-signed-in-with-passkey");
});

test("invite link, sign up, Not now: signed in, in the group", async ({ page, browser }) => {
  const { group, link } = await invite(browser);
  const username = await signUp(page, link);
  await page.getByRole("button", { name: "Not now" }).click();
  await expectWelcome(page, group);
  await shot(page, "7-not-now-signed-in");
  expect((await credentials(username)).map((c) => c.type)).toEqual(["password"]);
  // the same page on a phone: no installer there, so the line names a computer
  const phone = await (await browser.newContext({ viewport: devices["iPhone 13"].viewport, userAgent: devices["iPhone 13"].userAgent, isMobile: true, hasTouch: true, storageState: await page.context().storageState() })).newPage();
  await phone.goto("/download?welcome");
  await expect(phone.getByText(`You're in ${group}. Next: open this page on your computer to get the desktop app.`)).toBeVisible();
  expect(await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await shot(phone, "8-phone");
  await phone.context().close();
});
