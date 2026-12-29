// The first visit of a new person (easy-first-sign-in D4, real Keycloak, Chromium virtual authenticator over CDP): invite
// link -> sign up -> "Add a passkey" without typing the new password again (the realm's `keyconnect registration` flow
// records level 1) -> signed in, in the group. Then a passkey-only sign-in; "Not now" lands signed in as well.
// KC_SHOTS=<dir>: a screenshot of every step.
import { randomBytes } from "node:crypto";
import type { Browser, Page } from "@playwright/test";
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
  const [group, lead] = [`signup-${tag}`, { username: `lead-${tag}`, password: randomBytes(12).toString("hex") }];
  const made = await (await admin())("POST", "/keyconnect/users", {
    username: lead.username, email: `${lead.username}@test.invalid`, firstName: "Ana", lastName: "Lead", enabled: true, emailVerified: true,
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
  const username = `nora-${randomBytes(4).toString("hex")}`;
  const password = randomBytes(12).toString("hex");
  await resetRateLimits();
  await page.goto(link);
  await expect(page.getByRole("button", { name: "Create account" })).toBeVisible();
  await shot(page, "1-invite");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.locator("#kc-page-title")).toHaveText("Create your account");
  await expect(page.getByLabel("First name")).toBeVisible(); // not the raw attribute name
  await page.locator("#email").fill(`${username}@test.invalid`);
  await page.locator("#username").fill(username);
  await page.locator("#firstName").fill("Nora");
  await page.locator("#lastName").fill("Park");
  await page.locator("#password").fill(password);
  await page.locator("#password-confirm").fill(password);
  await shot(page, "2-sign-up");
  await page.locator("#kc-register").click();
  await expect(page.locator("#kc-page-title")).toHaveText("Add a passkey"); // not "Sign in" with the password again
  await expect(page.locator("#password")).toHaveCount(0);
  await page.waitForLoadState("load"); // js/webauthn-register.js (module) attaches the button
  await shot(page, "3-add-a-passkey");
  await expectAccessible(page);
  return username;
}

async function expectInGroup(page: Page, group: string) {
  await page.waitForURL((u) => u.pathname.startsWith("/metrics"));
  await expect(page.locator("main h1")).toBeVisible();
  expect((await (await page.request.get("/api/web/me")).json()).group.name).toBe(group);
}

async function credentialTypes(username: string): Promise<string[]> {
  const api = await admin();
  const [user] = await (await api("GET", `/keyconnect/users?exact=true&username=${username}`)).json();
  return (await (await api("GET", `/keyconnect/users/${user.id}/credentials`)).json()).map((c: { type: string }) => c.type).sort();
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
  const username = await signUp(page, link);
  await page.getByRole("button", { name: "Add a passkey" }).click();
  await expectInGroup(page, group);
  await shot(page, "4-signed-in");
  expect(await credentialTypes(username)).toEqual(["password", "webauthn-passwordless"]);

  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL(/\/auth\/realms\//);
  await page.waitForLoadState("load");
  await shot(page, "5-sign-in");
  await page.getByRole("button", { name: "Use a passkey" }).click();
  await expectInGroup(page, group); // no password, no second offer
  await shot(page, "6-signed-in-with-passkey");
});

test("invite link, sign up, Not now: signed in, in the group", async ({ page, browser }) => {
  const { group, link } = await invite(browser);
  const username = await signUp(page, link);
  await page.getByRole("button", { name: "Not now" }).click();
  await expectInGroup(page, group);
  await shot(page, "7-not-now-signed-in");
  expect(await credentialTypes(username)).toEqual(["password"]);
});
