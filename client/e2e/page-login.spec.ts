// A sign-in started on the website (desktop-client "Sign-in started on the website", task 8.22): the app names provider,
// account and server and opens nothing before Continue. Provider logos in the lists (task 8.21).
import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { emit, open, type Fx } from "./fake";

const LOGIN = "7f0c8a52-1d2e-4c55-9a51-0d5b3e3c9a10";
const PAGE = { login_id: LOGIN, kind: "browser", provider_name: "Claude", account_name: "Team Claude", group_name: "platform", sign_in_again: false };
const fx = (page: unknown = PAGE): Fx => ({
  me: { name: "Ana Kovacs", group: { id: "g", name: "platform" }, notifications: {} }, accounts: [], gifts: { received: [], given: [] }, queue: { items: [], spare: [] },
  askable: [], asks: { incoming: [], outgoing: [] }, writes: [], reads: [], get: { [`/api/app/logins/${LOGIN}/page`]: page },
});
const calls = (page: any, cmd: string) => page.evaluate((c: string) => (globalThis as any).kcCalls.filter((x: any) => x.cmd === c).map((x: any) => x.args), cmd);
const sheet = (page: any) => page.locator(".sheet");
const signedIn = { signed_in: true, onboarded: true };

test("the link asks first: provider, account, group and server; Continue answers yes", async ({ page }) => {
  await open(page, fx(), signedIn);
  await emit(page, "kc://status", { setup: false, ...signedIn, server: "https://keyconnect.example.com", host: "keyconnect.example.com", notices: [], accounts: [], signin_link: LOGIN });
  await expect(sheet(page)).toContainText("Sign in to Claude?");
  for (const t of ["Team Claude", "platform", "keyconnect.example.com", "Continue only if you just started this on the website."]) await expect(sheet(page)).toContainText(t);
  expect((await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze()).violations).toEqual([]);
  expect(await calls(page, "answer_signin")).toEqual([]);
  await sheet(page).getByRole("button", { name: "Continue" }).click();
  await expect(sheet(page)).toHaveCount(0);
  expect(await calls(page, "answer_signin")).toEqual([{ yes: true }]);
});

test("the link that started the app is asked too; Cancel answers no and it stays away", async ({ page }) => {
  await open(page, fx({ ...PAGE, group_name: null, sign_in_again: true }), { ...signedIn, signin_link: LOGIN });
  await expect(sheet(page)).toContainText("Sign in again to Claude?");
  await expect(sheet(page)).toContainText("All groups");
  await sheet(page).getByRole("button", { name: "Cancel" }).click();
  await expect(sheet(page)).toHaveCount(0);
  expect(await calls(page, "answer_signin")).toEqual([{ yes: false }]);
});

test("a link from someone else: the server's words, nothing to continue", async ({ page }) => {
  const f = fx();
  await page.addInitScript(() => { const get = globalThis.fetch; globalThis.fetch = (u, o) => (String(u).endsWith("/page")
    ? Promise.resolve(new Response(JSON.stringify({ error: { message: "Someone else started this sign-in. Start your own on the website.", type: "keyconnect_forbidden" } }), { status: 403 })) : get(u, o)); });
  await open(page, f, { ...signedIn, signin_link: LOGIN });
  await expect(sheet(page).getByRole("alert")).toContainText("Someone else started this sign-in.");
  await expect(sheet(page).getByRole("button", { name: "Continue" })).toHaveCount(0);
  await expect(sheet(page).getByRole("button", { name: "Close" })).toBeVisible();
});

test("a failed start stays in the sheet with the reason", async ({ page }) => {
  await page.addInitScript(() => { (globalThis as any).kcReplies = { answer_signin: () => { throw { message: "Port 53692 is in use by another program" }; } }; });
  await open(page, fx(), { ...signedIn, signin_link: LOGIN });
  await sheet(page).getByRole("button", { name: "Continue" }).click();
  await expect(sheet(page).getByRole("alert")).toContainText("Port 53692 is in use");
});

test("providers show their logo, others two letters", async ({ page }) => {
  const f = fx(); f.providers = [{ id: "claude", name: "Claude", login: "browser" }, { id: "odd_ai", name: "Odd AI", login: "api_key", straightforward: true }];
  await open(page, f, signedIn);
  await page.getByRole("button", { name: "Connect account" }).click();
  await expect(page.locator('[data-arg="claude"] .logo use')).toHaveAttribute("href", "#p-anthropic");
  expect((await page.locator('[data-arg="claude"] .logo svg').boundingBox())!.width).toBe(18);
  expect(await page.locator("#p-anthropic path").count()).toBeGreaterThan(0);
  await expect(page.locator('[data-arg="odd_ai"] .logo')).toHaveText("Od");
});

test("the header shows the product's key, as on the website", async ({ page }) => {
  await open(page, fx(), signedIn);
  const mark = page.locator(".app-head .brand-mark");
  await expect(mark.locator("use")).toHaveAttribute("href", "#i-key");
  await expect(mark).toHaveText("");
  expect((await mark.boundingBox())!.width).toBe(26);
});
