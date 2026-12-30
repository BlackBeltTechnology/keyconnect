// One browser, two people (easy-first-sign-in D7, real Keycloak): Ben is signed in on the website, then Nora signs in
// through the desktop app in the same browser. Keycloak keeps one browser session, so Ben's ends there. The website must
// never become Nora quietly, and a page still showing Ben must never act as Nora. KC_SHOTS=<dir>: screenshots.
import { createHash, randomBytes } from "node:crypto";
import type { Page } from "@playwright/test";
import { expect, expectAccessible, resetRateLimits, signInAs, skipPasskeyOffer, test } from "./fixtures";
import { GROUP, REALM } from "./global-setup";
import { admin } from "./keycloak-admin";
import { place } from "./membership";

test.setTimeout(120_000);

const LOOPBACK = "http://127.0.0.1:53682/callback"; // nothing listens there: the app's side ends with the code
const shot = async (page: Page, name: string) => {
  if (process.env.KC_SHOTS) await page.screenshot({ path: `${process.env.KC_SHOTS}/${test.info().project.name}-${name}.png` });
};

type Person = { username: string; password: string; id: string; name: string };
async function person(first: string): Promise<Person> {
  const p = { username: `${first.toLowerCase()}-${randomBytes(4).toString("hex")}@test.invalid`, password: randomBytes(12).toString("hex") };
  const made = await (await admin())("POST", `/${REALM}/users`, {
    username: p.username, email: p.username, firstName: first, lastName: "Switch", enabled: true, emailVerified: true,
    credentials: [{ type: "password", value: p.password, temporary: false }],
  });
  expect(made.status).toBe(201);
  const id = made.headers.get("location")!.split("/").pop()!;
  place(id, GROUP);
  return { ...p, id, name: `${first} Switch` };
}

/** Access tokens of the website's client live `seconds`: the session renews at Keycloak on nearly every request. */
async function tokenLife(seconds: string) {
  const api = await admin();
  const [client] = await (await api("GET", `/${REALM}/clients?clientId=kc-web`)).json();
  const r = await api("PUT", `/${REALM}/clients/${client.id}`, { ...client, attributes: { ...client.attributes, "access.token.lifespan": seconds } });
  expect(r.status).toBe(204);
}

/** The app's "Add account": its sign-in page in a new tab of the same browser, answered by somebody else. */
async function appSignIn(page: Page, who: Person) {
  const tab = await page.context().newPage();
  const challenge = createHash("sha256").update(randomBytes(32).toString("base64url")).digest("base64url");
  const q = new URLSearchParams({ prompt: "login", response_type: "code", client_id: "kc-desktop", redirect_uri: LOOPBACK, scope: "openid offline_access", state: "s", code_challenge: challenge, code_challenge_method: "S256" });
  await tab.goto(`/auth/realms/${REALM}/protocol/openid-connect/auth?${q}`);
  await shot(tab, "1-app-sign-in-page");
  await tab.locator("#reset-login").click();
  await tab.locator("#username").fill(who.username);
  await tab.locator("#password").fill(who.password);
  const back = tab.waitForRequest((r) => r.url().startsWith(LOOPBACK));
  await tab.locator("#kc-login").click();
  expect(new URL((await back).url()).searchParams.get("code")).toBeTruthy();
  await tab.close();
}

const me = async (page: Page) => { const r = await page.request.get("/api/web/me"); return r.ok() ? (await r.json()).name : r.status(); };

// Serial: the token lifespan belongs to the client.
test.describe.serial("one browser, two people", () => {
  test.beforeAll(() => tokenLife("11"));
  test.afterAll(() => tokenLife(""));

  test("the website asks when Keycloak returns another person, and never switches quietly", async ({ page }) => {
    const [ben, nora] = [await person("Ben"), await person("Nora")];
    await signInAs(page, ben);
    expect(await me(page)).toBe(ben.name);
    await appSignIn(page, nora);
    await page.waitForTimeout(2_000); // the renewal is due, and the sign-in below is clearly later than Nora's
    await page.goto("/api-access");
    await expect(page.locator("main h1, #kc-page-title").first()).toBeVisible();
    await shot(page, "2-website-after");
    // not Nora's website: a sign-in page that names her and offers another account
    await expect(page.locator("#kc-attempted-username")).toContainText(nora.username);
    await expect(page.getByRole("alert")).toHaveText("Enter your password to continue, or use a different account.");
    await expectAccessible(page);
    expect(await me(page)).not.toBe(nora.name);
    await page.locator("#reset-login").click();
    await page.locator("#username").fill(ben.username);
    await page.locator("#password").fill(ben.password);
    await page.locator("#kc-login").click();
    await skipPasskeyOffer(page);
    await page.waitForURL((u) => u.pathname === "/api-access"); // where Ben was
    expect(await me(page)).toBe(ben.name);
  });

  test("a page that still shows Ben cannot act as Nora, and says who is signed in now", async ({ page }) => {
    const [ben, nora] = [await person("Ben"), await person("Nora")];
    await signInAs(page, ben, "/api-access");
    // Nora signs in on the website itself in another tab: the browser's session is hers now
    const tab = await page.context().newPage();
    await page.context().clearCookies({ name: "__Host-kc-session" });
    await page.context().clearCookies({ name: /KEYCLOAK|AUTH_SESSION/ });
    await signInAs(tab, nora);
    await resetRateLimits();
    await page.getByRole("button", { name: "New key" }).click();
    await page.locator("#key-name").fill("from-bens-page");
    await page.getByRole("button", { name: "Create key" }).click();
    await expect(page.getByText("Could not create the key")).toBeVisible();
    expect(await (await tab.request.get("/api/web/keys")).json()).toEqual([]);
    await page.getByRole("button", { name: "Cancel" }).click();
    await page.getByRole("link", { name: "Desktop app", exact: true }).click();
    await expect(page.getByRole("heading", { name: `${nora.name} is signed in now` })).toBeVisible();
    await shot(page, "3-stale-page");
    await expectAccessible(page);
    await page.getByRole("button", { name: `Continue as Nora` }).click();
    await expect(page.locator(".sidebar-foot")).toContainText(nora.name);
  });

  test("Add a passkey on Ben's page never adds it to Nora", async ({ page }) => {
    const [ben, nora] = [await person("Ben"), await person("Nora")];
    await signInAs(page, ben);
    await appSignIn(page, nora);
    await page.waitForTimeout(2_000);
    await page.goto("/api/web/auth/passkey?return_to=/metrics");
    await expect(page.locator("#kc-page-title")).toBeVisible();
    await shot(page, "4-add-passkey");
    await expect(page.locator("#registerWebAuthn")).toHaveCount(0);
    await expect(page.locator("#kc-attempted-username")).toContainText(nora.username);
  });
});
