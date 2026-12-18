// L3 (task 9.11): desktop-client "Sign in again from the account row" and "Sign in again outcomes". A needs-login row
// shows "Signed out" and "Sign in again" under the name without opening it; the button starts the provider login for that
// account (`account_id`) in the login sheet "Sign in again to <name>"; success, different account, cancel, device code,
// and the "needs login" notification click (shell `kc://go` "relogin:<id>").
import { test, expect, type Page } from "@playwright/test";
import { emit, open, type Fx } from "./fake";

const win = (used: number) => ({ window: "week", used_pct: used, reset_at: new Date(Date.now() + 3 * 3600e3).toISOString(), known: true });
const own = (id: string, label: string, o: Record<string, unknown> = {}) => ({
  id, label, provider: "claude", provider_name: "Claude", plan: "subscription_window", status: "active", paused_by: null, windows: [win(35)], left_pct: 65,
  sharing_enabled: true, limit_pct: 60, leftovers_enabled: false, limit_min_pct: 10, limit_max_pct: 80, weekly_budget_usd: null,
  plan_name: "Max", fee_usd: null, fee_by_owner: false, provider_email: "ben@northwind.dev",
  gifts_given: [{ gift_id: "g-ana", receiver: { user_id: "u-ana", name: "Ana Kovacs" }, amount: "10", unit: "pct", window_label: "week", ends_at: null }], ...o,
});
const provider = (id: string, name: string, login: string) => ({
  id, name, family: id, login, plan: "subscription_window", sign_in_site: login === "browser" ? `${id}.example` : null,
  needs_weekly_budget: false, device_code_fallback: false, generated: false, straightforward: true, needs_base_url: false, key_hint: null, model_count: 3, fields: [],
});
const H = 3600e3;
// a stale snapshot as the server sends it: no used_pct, the last known value and when it was seen (9.11)
const staleWin = (window: string, last: number, seenH: number, resetH: number) => ({ window, used_pct: null, known: false, last_used_pct: last,
  observed_at: new Date(Date.now() - seenH * H).toISOString(), reset_at: new Date(Date.now() + resetH * H).toISOString() });
const DIFFERENT = "This is a different account; connect it as a new account";
const NOTE = "Signed in again. Sharing and gifts are unchanged.";

function fixtures(): Fx {
  return {
    me: { user_id: "u-ben", name: "Ben Okafor", email: "ben@northwind.dev", group: { id: "g1", name: "platform" }, group_state: "one",
      notifications: { asks: true, answers: true, login_expiry: true, gift_almost_gone: false, running_low: true } },
    accounts: [own("a1", "Claude Max", { status: "needs_login", left_pct: null, windows: [staleWin("5h", 48, 2, -1), staleWin("7d", 58, 2, 96)] }), own("a2", "Copilot", { provider: "copilot", provider_name: "GitHub Copilot", status: "needs_login", gifts_given: [] })],
    gifts: { received: [], given: [] }, queue: { items: [{ kind: "own", account_id: "a1" }, { kind: "spare" }] }, askable: [],
    asks: { incoming: [], outgoing: [] }, writes: [], bodies: [],
    providers: [provider("claude", "Claude", "browser"), provider("copilot", "GitHub Copilot", "device")],
  };
}
const onlyDark = (name: string) => test.skip(name !== "dark", "theme-independent");
const card = (page: Page, name: string) => page.locator(".card:has(.row-btn)").filter({ has: page.getByText(name, { exact: true }) });
const logins = (page: Page) => page.evaluate(() => (globalThis as any).kcCalls.filter((c: any) => c.cmd === "connect_login").map((c: any) => c.args.body));
const held = (page: Page) => page.addInitScript(() => {
  (globalThis as any).kcReplies = { connect_login: () => new Promise((r) => { (globalThis as any).kcFinish = r; }) };
});

test("needs-login row: Signed out and Sign in again on the closed row, Disconnect only when opened", async ({ page }) => {
  const fx = fixtures(); await open(page, fx);
  const c = card(page, "Claude Max");
  await expect(c.getByText("Signed out", { exact: true })).toBeVisible();
  const btn = c.getByRole("button", { name: "Sign in again" });
  await expect(btn).toBeVisible();
  await expect(c.getByRole("button", { name: "Disconnect" })).toHaveCount(0);
  // last known usage stays, dimmed: % left from the stored values, both bars, reset lines, when it was seen
  await expect(c.locator(".free.stale")).toContainText("42%");
  await expect(c.locator(".stale .bar")).toHaveCount(2);
  await expect(c.getByText("5-hour · New tokens arrived", { exact: true })).toBeVisible(); // reset already passed
  await expect(c.getByText(/^Weekly · New tokens in 4 days$/)).toBeVisible();
  await expect(c.getByText("Last known 2 h ago", { exact: true })).toBeVisible();
  expect(Number(await c.locator(".stale .bar").first().evaluate((el) => getComputedStyle(el).opacity))).toBeLessThan(1);
  // not crowded: the name keeps one line, badge and button share one line
  const name = c.locator(".row-btn .title").first();
  expect(await name.evaluate((el) => Math.round(el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight)))).toBe(1);
  const b = (await c.locator(".relogin .badge").boundingBox())!; const k = (await btn.boundingBox())!;
  expect(Math.abs(b.y + b.height / 2 - (k.y + k.height / 2))).toBeLessThan(2);
  await c.getByRole("button", { name: /Claude Max/ }).first().click();
  await expect(c.getByRole("button", { name: "Disconnect" })).toBeVisible();
  await expect(c.getByText("Others can't use it until you sign in again. Your settings and gifts stay as they are.")).toBeVisible();
  await expect(btn).toBeVisible();
});

test("browser sign-in again: sheet titled for the account, account_id posted, success note, row back to normal", async ({ page, context }, info) => {
  onlyDark(info.project.name);
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const fx = fixtures(); await held(page); await open(page, fx);
  await card(page, "Claude Max").getByRole("button", { name: "Sign in again" }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet.getByRole("heading", { name: "Sign in again to Claude Max" })).toBeVisible();
  await expect(sheet.getByRole("textbox", { name: "Name (optional)" })).toHaveCount(0);
  expect(await logins(page)).toEqual([{ provider_id: "claude", account_id: "a1" }]);
  const link = "https://claude.example/oauth/authorize?state=S";
  await emit(page, "kc://login-url", link);
  await sheet.getByRole("button", { name: "Copy sign-in link" }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(link);
  await expect(sheet.getByRole("button", { name: "Open browser" })).toBeVisible();
  fx.accounts[0] = { ...fx.accounts[0], status: "active", windows: [win(35)], left_pct: 65 }; // fresh usage after the sign-in
  await page.evaluate(() => (globalThis as any).kcFinish({ status: "done", account_id: "a1", account_label: "Claude Max" }));
  await expect(page.getByRole("status").filter({ hasText: NOTE })).toBeVisible();
  await expect(page.locator(".sheet")).toHaveCount(0);
  const c = card(page, "Claude Max");
  await expect(c.getByText("Group 60% · Ana 10%")).toBeVisible();
  await expect(c.getByRole("button", { name: "Sign in again" })).toHaveCount(0);
});

test("different provider account: Not signed in with the server's message, Try again, old login kept", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); await held(page); await open(page, fx);
  await card(page, "Claude Max").getByRole("button", { name: "Sign in again" }).click();
  await page.evaluate((m) => (globalThis as any).kcFinish({ status: "failed", message: m }), DIFFERENT);
  const sheet = page.getByRole("dialog");
  await expect(sheet.getByRole("heading", { name: "Not signed in" })).toBeVisible();
  await expect(sheet.getByRole("alert")).toHaveText(DIFFERENT);
  await sheet.getByRole("button", { name: "Try again" }).click();
  expect(await logins(page)).toEqual([{ provider_id: "claude", account_id: "a1" }, { provider_id: "claude", account_id: "a1" }]);
  await page.evaluate((m) => (globalThis as any).kcFinish({ status: "failed", message: m }), DIFFERENT);
  await sheet.locator(".actions").getByRole("button", { name: "Close" }).click();
  await expect(page.locator(".sheet")).toHaveCount(0);
  await expect(card(page, "Claude Max").getByRole("button", { name: "Sign in again" })).toBeVisible();
  expect(fx.writes).toEqual([]);
});

test("cancel: closing the sheet changes nothing", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); await held(page); await open(page, fx);
  await card(page, "Claude Max").getByRole("button", { name: "Sign in again" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
  await expect(page.locator(".sheet")).toHaveCount(0);
  await page.evaluate(() => (globalThis as any).kcFinish({ status: "failed", message: "Sign-in did not finish" })); // late answer is ignored
  await expect(page.locator(".sheet")).toHaveCount(0);
  await expect(card(page, "Claude Max").getByText("Signed out", { exact: true })).toBeVisible();
  expect(fx.writes).toEqual([]);
});

test("device code sign-in again: code sheet, done shows the note; cancel deletes the pending login", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  fx.get = { "/api/app/logins/l9": { login_id: "l9", status: "done", account_id: "a2", message: null } };
  await page.clock.install();
  await page.addInitScript(() => {
    (globalThis as any).kcReplies = { connect_login: () => ({ kind: "device", login_id: "l9", device: { verification_uri: "https://github.com/login/device", user_code: "WDJB-MJHT", interval_s: 5 } }) };
  });
  await open(page, fx);
  await card(page, "Copilot").getByRole("button", { name: "Sign in again" }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet.getByRole("heading", { name: "Sign in again to Copilot" })).toBeVisible();
  await expect(sheet.getByLabel("Device code")).toHaveText("WDJB-MJHT");
  await expect(sheet.getByRole("button", { name: "Copy and open" })).toBeVisible();
  expect(await logins(page)).toEqual([{ provider_id: "copilot", account_id: "a2" }]);
  await sheet.getByRole("button", { name: "Cancel" }).click();
  await expect.poll(() => fx.writes).toContain("DELETE /api/app/logins/l9");
  await card(page, "Copilot").getByRole("button", { name: "Sign in again" }).click();
  await page.clock.runFor(6_000);
  await expect(page.getByRole("status").filter({ hasText: NOTE })).toBeVisible();
  await expect(page.locator(".sheet")).toHaveCount(0);
});

test("needs-login notification click opens the same sheet; an account not in the list just shows Accounts", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); await held(page); await open(page, fx);
  await page.getByRole("tab", { name: /Asks/ }).click();
  await emit(page, "kc://go", "relogin:a1");
  await expect(page.getByRole("dialog").getByRole("heading", { name: "Sign in again to Claude Max" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Accounts" })).toHaveAttribute("aria-selected", "true");
  expect(await logins(page)).toEqual([{ provider_id: "claude", account_id: "a1" }]);
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("tab", { name: /Asks/ }).click();
  await emit(page, "kc://go", "relogin:gone");
  await expect(page.getByRole("tab", { name: "Accounts" })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator(".sheet")).toHaveCount(0);
});

test("stale usage on a signed-in row (refresh failing) keeps the last known values too", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  fx.accounts = [own("a3", "Work", { status: "refresh_failing", left_pct: null, sharing_enabled: false, gifts_given: [], windows: [staleWin("7d", 30, 3, 24)] })];
  await open(page, fx);
  const c = card(page, "Work");
  await expect(c.locator(".free.stale")).toContainText("70%");
  await expect(c.locator(".stale .bar")).toHaveCount(1);
  await expect(c.getByText("Last known 3 h ago", { exact: true })).toBeVisible();
  await expect(c.getByRole("button", { name: "Sign in again" })).toHaveCount(0);
});
