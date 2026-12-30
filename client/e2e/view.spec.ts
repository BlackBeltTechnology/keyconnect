// L3 tests of the bundled desktop view against a fake /api/app/* (tasks 12.4, 12.15, 12.17, 12.21, 12.24, 12.34, 12.40, 12.44,
// 12.56, 12.57, 12.58, 12.60, 12.63, 12.69, 12.78). Shell events are pushed with `kcBridge.emit`, shell commands land in `kcCalls`.
import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { emit, open, type Fx } from "./fake";

const person = (name: string) => ({ user_id: `u-${name.split(" ")[0].toLowerCase()}`, name });
const win = (used: number) => ({ window: "week", used_pct: used, reset_at: new Date(Date.now() + 3 * 3600e3).toISOString(), known: true });
const own = (id: string, label: string, o: Record<string, unknown> = {}) => ({
  id, label, provider: "claude", provider_name: "Claude", plan: "subscription_window", status: "active", paused_by: null, windows: [win(35)], left_pct: 65,
  sharing_enabled: false, limit_pct: 60, leftovers_enabled: false, limit_min_pct: 10, limit_max_pct: 80, weekly_budget_usd: null,
  plan_name: null, fee_usd: null, fee_by_owner: false, provider_email: null, gifts_given: [], ...o,
});
const giftTo = (name: string, amount: string) => ({ gift_id: `g-${name}`, receiver: person(name), amount, unit: "pct", window_label: "week", ends_at: null });
const ask = (id: string, name: string, amount = "10") => ({
  ask_id: id, account_id: "a2", account_label: "Claude Max", asker: person(name), owner: person("Ben Miller"), amount, unit: "pct",
  duration: "1w", window_label: "week", message: null, status: "open", created_at: new Date(Date.now() - 600e3).toISOString(), max_give: "50", room_ok: true,
});

function fixtures(): Fx {
  return {
    me: { user_id: "u-ben", name: "Ben Miller", email: "ben@example.com", group: { id: "g1", name: "platform" }, group_state: "one",
      notifications: { asks: true, answers: true, login_expiry: true, gift_almost_gone: false, running_low: true } },
    accounts: [own("a1", "GLM Coding Plan"), own("a2", "Claude Max", { sharing_enabled: true }), own("a3", "ChatGPT Pro", { gifts_given: [giftTo("Ana Silva", "10")] })],
    gifts: { received: [], given: [] }, queue: { items: [{ kind: "own", account_id: "a1" }, { kind: "spare" }] }, askable: [],
    asks: { incoming: [], outgoing: [] }, writes: [],
  };
}

const onlyDark = (name: string) => test.skip(name !== "dark", "theme-independent");

test("12.4 asks count 0, 2, 1 and connected footer", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); await open(page, fx);
  const tab = page.getByRole("tab", { name: /Asks/ });
  await expect(tab.locator(".count")).toHaveCount(0);
  await expect(page.getByTestId("footer")).toHaveText("Connected · keyconnect.example.com");
  fx.asks.incoming = [ask("r1", "Priya Raman"), ask("r2", "Kenji Watanabe")];
  await emit(page, "kc://refresh");
  await expect(tab.locator(".count")).toHaveText("2");
  await tab.click();
  await page.getByRole("button", { name: /^Yes, give/ }).first().click();
  await expect(tab.locator(".count")).toHaveText("1");
});

test("12.15 sharing lines of own accounts", async ({ page }, info) => {
  onlyDark(info.project.name);
  await open(page, fixtures());
  await expect(page.getByText("Only you", { exact: true })).toBeVisible();
  await expect(page.getByText("Group 60%", { exact: true })).toBeVisible();
  await expect(page.getByText("Ana 10%", { exact: true })).toBeVisible();
});

test("12.17 no accounts yet only with no own accounts and no gifts", async ({ page }, info) => {
  onlyDark(info.project.name);
  const empty = "No accounts yet.";
  const gift = { gift_id: "g1", account_id: "x", account_label: "Copilot", giver: person("Tomás Herrera"), receiver: person("Ben Miller"), amount: "10", unit: "pct",
    window_label: "month", status: "active", left_pct: 8, used_pct: 2, reset_at: null, ends_at: null };
  for (const [accounts, received, shown] of [[[], [], true], [[], [gift], false], [[own("a1", "Claude Max")], [], false]] as const) {
    const fx = fixtures(); fx.accounts = [...accounts]; fx.gifts = { received: [...received], given: [] };
    await open(page, fx);
    await expect(page.getByText(empty, { exact: true })).toHaveCount(shown ? 1 : 0);
    await expect(page.getByRole("button", { name: "Connect account" })).toHaveCount(shown ? 1 : 0);
    await expect(page.getByRole("button", { name: "Ask for tokens" })).toHaveCount(shown ? 1 : 0);
  }
});

test("12.24 five open asks disable every Ask button until one is answered", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  const other = (id: string, name: string) => ({ account_id: id, label: `${name.split(" ")[0]} Claude`, owner: person(name), unit: "pct",
    window_label: "week", max_amount: "50", can_ask: true, reason: null });
  fx.askable = [other("k1", "Kenji Watanabe"), other("p1", "Priya Raman")];
  fx.asks.outgoing = [1, 2, 3, 4, 5].map((i) => ({ ...ask(`o${i}`, "Ben Miller"), account_id: `x${i}` }));
  await open(page, fx);
  await page.getByRole("tab", { name: /Asks/ }).click();
  const buttons = [page.getByRole("button", { name: "Ask Kenji" }), page.getByRole("button", { name: "Ask Priya" }), page.getByRole("button", { name: "Ask for tokens" })];
  for (const b of buttons) await expect(b).toBeDisabled();
  await expect(page.getByText("You have 5 open asks. Wait for an answer first.", { exact: false })).toHaveCount(1);
  fx.asks.outgoing[0].status = "no";
  await emit(page, "kc://refresh");
  for (const b of buttons) await expect(b).toBeEnabled();
  await expect(page.getByText("You have 5 open asks", { exact: false })).toHaveCount(0);
});

test("12.21 a gift that ended while away is announced once and leaves the queue", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  const gift = { gift_id: "g1", account_id: "x1", account_label: "Claude Max", giver: person("Ana Silva"), receiver: person("Ben Miller"),
    amount: "10", unit: "pct", window_label: "week", status: "active", left_pct: 80, used_pct: 20, reset_at: null, ends_at: null };
  fx.gifts.received = [gift];
  fx.queue = { items: [{ kind: "own", account_id: "a1" }, { kind: "gift", gift_id: "g1" }, { kind: "spare" }] };
  await open(page, fx);
  await expect(page.getByText("Ana gives you 10%", { exact: false }).first()).toBeVisible();
  fx.gifts.received = []; fx.queue = { items: [{ kind: "own", account_id: "a1" }, { kind: "spare" }] };
  const msg = page.getByText("Ana's gift on Claude Max ended. It left your queue.");
  await emit(page, "kc://event", { id: 9, type: "gift.ended", data: { gift_id: "g1", reason: "expired" } });
  await expect(msg).toBeVisible();
  await expect(page.getByText("Ana gives you 10%", { exact: false })).toHaveCount(0);
  await expect(msg).toHaveCount(0, { timeout: 5000 });
  await emit(page, "kc://event", { id: 10, type: "gift.ended", data: { gift_id: "g1", reason: "expired" } });
  await page.waitForTimeout(300);
  await expect(msg).toHaveCount(0);
});

test("12.34 settings without keys or admin", async ({ page }, info) => {
  onlyDark(info.project.name);
  const texts: string[] = [];
  for (const me of [{ name: "Ben Miller", email: "ben@example.com" }, { name: "Ada Okafor", email: "ada@example.com" }]) {
    const fx = fixtures(); fx.me = { ...fx.me, ...me };
    await open(page, fx);
    await page.getByRole("button", { name: "Settings" }).click();
    const text = await page.locator(".window").innerText();
    expect(text).not.toContain("sk-");
    expect(text).not.toMatch(/gateway\.|kcadmin\.|admin/i);
    texts.push(text.replace(me.name, "").replace(me.email, "").replace(/\b[A-Z]{2}\b/, "").replace(`Signs ${me.name.split(" ")[0]} out`, "Signs out"));
    await page.getByRole("row", { name: /API key and tool setup/ }).or(page.locator(".row", { hasText: "API key and tool setup" })).getByRole("button", { name: "Open" }).click();
    await page.locator(".row", { hasText: "Usage metrics" }).getByRole("button", { name: "Open" }).click();
    const calls = await page.evaluate(() => (globalThis as any).kcCalls.filter((c: any) => c.cmd === "open_page").map((c: any) => c.args.page));
    expect(calls).toEqual(["api-access", "metrics"]);
  }
  expect(texts[0]).toBe(texts[1]);
});

test("12.40 footer follows the connection state", async ({ page }, info) => {
  onlyDark(info.project.name);
  await open(page, fixtures());
  const base = await page.evaluate(() => (globalThis as any).kcCalls.length);
  expect(base).toBeGreaterThan(0);
  // fix-desktop-reconnecting: two states only. Connected (stream or poll in the last 60 s): no warning colour;
  // Reconnecting… (no contact for 60 s): the warning dot.
  for (const [footer, text, dot] of [["connected", "Connected · keyconnect.example.com", "--ok"],
    ["reconnecting", "Reconnecting… · keyconnect.example.com", "--warn"]]) {
    await emit(page, "kc://status", { setup: false, server: "https://keyconnect.example.com", host: "keyconnect.example.com", footer, footer_text: text, notices: [] });
    await expect(page.getByTestId("footer")).toHaveText(text);
    const [got, want] = await page.evaluate((v) => {
      const d = document.querySelector(".foot .dot")!;
      const probe = document.createElement("span");
      probe.style.color = `var(${v})`;
      document.body.append(probe);
      const w = getComputedStyle(probe).color;
      probe.remove();
      return [getComputedStyle(d).backgroundColor, w];
    }, dot);
    expect(got).toBe(want);
  }
  // No session: the app shows the setup wizard (sign-in step); the footer model reads "Signed out" (Rust L1 test).
  await emit(page, "kc://status", { setup: true, server: "https://keyconnect.example.com", host: "keyconnect.example.com", footer: "signed_out", footer_text: "Signed out", notices: [] });
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test("12.44 ended gift leaves the sharing line", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); fx.accounts = [own("a2", "Claude Max", { sharing_enabled: true, gifts_given: [giftTo("Ana Silva", "10")] })];
  await open(page, fx);
  await expect(page.getByText("Group 60% · Ana 10%", { exact: true })).toBeVisible();
  fx.accounts[0].gifts_given = [];
  await emit(page, "kc://event", { id: 7, type: "gift.ended", data: { gift_id: "g-Ana Silva", reason: "expired" } });
  await expect(page.getByText("Group 60%", { exact: true })).toBeVisible();
});

test("12.57 declining an Open in app link contacts nothing", async ({ page }, info) => {
  onlyDark(info.project.name);
  const hosts = new Set<string>();
  page.on("request", (r) => hosts.add(new URL(r.url()).host));
  await open(page, fixtures(), { setup: true, server: null, pending_link: { kind: "confirm", host: "keyconnect.example.com", text: "Connect to keyconnect.example.com?" } });
  await expect(page.getByRole("heading", { name: "Connect to keyconnect.example.com?" })).toBeVisible();
  await page.getByRole("button", { name: "No" }).click();
  await emit(page, "kc://status", { setup: true, server: null, pending_link: null, footer: "signed_out", footer_text: "Signed out", notices: [] });
  await expect(page.getByRole("heading", { name: "Connect to your server" })).toBeVisible();
  const calls = await page.evaluate(() => (globalThis as any).kcCalls.filter((c: any) => c.cmd === "answer_link"));
  expect(calls).toEqual([{ cmd: "answer_link", args: { yes: false } }]);
  expect([...hosts]).toEqual(["127.0.0.1:4798"]);
});

test("gate-tray-menu-before-setup: tray screen requests keep the setup wizard", async ({ page }, info) => {
  onlyDark(info.project.name);
  await open(page, fixtures(), { setup: true, server: null });
  const setupWin = page.getByRole("application", { name: "KeyConnect setup" });
  await expect(setupWin).toBeVisible();
  for (const screen of ["settings", "requests", "ask", "connect"]) {
    await emit(page, "kc://go", screen);
    await expect(setupWin).toBeVisible();
    await expect(page.getByRole("heading", { name: "Connect to your server" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Back" })).toHaveCount(0);
    await expect(page.getByRole("dialog")).toHaveCount(0);
  }
  // Signed out after setup: the sign-in screen stays too, and "signin" still reaches it.
  const signedOut = { setup: true, signed_in: false, onboarded: true, server: "https://keyconnect.example.com", host: "keyconnect.example.com", pending_link: null, footer: "signed_out", footer_text: "Signed out", notices: [] };
  await emit(page, "kc://status", signedOut);
  await emit(page, "kc://go", "signin");
  await expect(page.getByRole("heading", { name: "Sign in to KeyConnect" })).toBeVisible();
  await emit(page, "kc://go", "settings");
  await expect(page.getByRole("heading", { name: "Sign in to KeyConnect" })).toBeVisible();
  await expect(setupWin).toBeVisible();
});

test("12.56 cancel on Finish in your browser, then Run setup again", async ({ page }, info) => {
  onlyDark(info.project.name);
  // The app's sign-in stays pending until Cancel (the late redirect and the stored token are L2, test_desktop_signin.py).
  await page.addInitScript(() => { (globalThis as any).kcReplies = { sign_in: () => new Promise(() => {}) }; });
  await open(page, fixtures(), { setup: true, server: null });
  await page.getByLabel("Server address").fill("keyconnect.example.com");
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Finish in your browser" })).toBeVisible();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
  await expect(page.locator('.steps [aria-current="step"]')).toContainText("Sign in");
  const calls = await page.evaluate(() => (globalThis as any).kcCalls.map((c: any) => c.cmd).filter((c: string) => c.startsWith("sign_in")));
  expect(calls).toEqual(["sign_in", "sign_in_cancel"]);
  await open(page, fixtures());
  await page.getByRole("button", { name: "Settings" }).click();
  await page.getByRole("button", { name: /Run setup again/ }).click();
  await expect(page.getByRole("heading", { name: "Connect to your server" })).toBeVisible();
  await expect(page.locator('.steps [aria-current="step"]')).toContainText("Server");
});

test("12.58 sharing edits are saved as made and stay after the popover closes (9.4)", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); await open(page, fx);
  await page.getByRole("button", { name: /^Claude Max/ }).click();
  const slider = page.getByRole("slider", { name: "Don't let others go over" });
  await slider.fill("70");
  await expect(page.getByText("Others can use your tokens until 70% are used. You are never stopped.")).toBeVisible();
  await page.locator('[data-bind="spare"]').check();
  await expect(page.getByText("Others can use your tokens until 70% are used. You are never stopped. Near the reset, others may also use what you likely won't.")).toBeVisible();
  await page.evaluate(() => { Object.defineProperty(document, "hidden", { value: true, configurable: true }); document.dispatchEvent(new Event("visibilitychange")); });
  await page.evaluate(() => { Object.defineProperty(document, "hidden", { value: false, configurable: true }); });
  await page.getByRole("button", { name: /^Claude Max/ }).click();
  await expect(page.getByRole("slider", { name: "Don't let others go over" })).toHaveValue("70");
  await expect(page.locator('[data-bind="spare"]')).toBeChecked();
  expect(fx.writes).toEqual(["PUT /api/app/accounts/a2/sharing", "PUT /api/app/accounts/a2/sharing"]);
});

test("12.60 answer from the notification updates the open popover", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); fx.asks.incoming = [ask("r1", "Ana Silva"), ask("r2", "Kenji Watanabe")];
  await open(page, fx);
  await page.getByRole("tab", { name: /Asks/ }).click();
  await expect(page.getByText("Ana asks: can I get 10% of your Claude Max every week?")).toBeVisible();
  // The Rust notification handler answered on the server, then asks the view to reload.
  fx.asks.incoming = fx.asks.incoming.filter((a: any) => a.ask_id !== "r1");
  fx.accounts[1].gifts_given = [giftTo("Ana Silva", "10")];
  await emit(page, "kc://event", { id: 9, type: "gift.started", data: {} });
  await expect(page.getByText("Ana asks: can I get 10% of your Claude Max every week?")).toHaveCount(0);
  await expect(page.getByRole("tab", { name: /Asks/ }).locator(".count")).toHaveText("1");
  await page.getByRole("tab", { name: "Accounts" }).click();
  await page.getByRole("button", { name: /^Claude Max/ }).click();
  await expect(page.getByText("Ana Silva · 10% every week")).toBeVisible();
});

test("12.69 failed save shows no saved message", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); fx.fail = { "PUT /api/app/accounts/a2/sharing": 500 };
  await open(page, fx);
  await page.getByRole("button", { name: /^Claude Max/ }).click();
  await page.getByRole("slider", { name: "Don't let others go over" }).fill("70");
  await expect(page.getByRole("alert").filter({ hasText: "Something went wrong" })).toBeVisible(); // next to the slider (9.4)
  await expect(page.getByText("Saved", { exact: true })).toHaveCount(0);
});

test("12.63 every screen passes axe and has no em dash", async ({ page }) => {
  const fx = fixtures();
  fx.asks = { incoming: [ask("r1", "Ana Silva")], outgoing: [{ ...ask("o1", "Ben Miller", "20"), owner: person("Kenji Watanabe"), account_label: "Gemini Pro" }] };
  fx.askable = [{ account_id: "k1", label: "Gemini Pro", owner: person("Kenji Watanabe"), unit: "pct", window_label: "day", max_amount: "50", can_ask: true, reason: null }];
  const check = async (what: string) => {
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(r.violations.map((v) => `${what}: ${v.id} ${v.nodes.map((n) => n.target).join(",")}`)).toEqual([]);
    expect(await page.locator("body").innerText()).not.toContain("\u2014");
  };
  fx.queue = { items: [{ kind: "own", account_id: "a1" }, { kind: "spare" }], low: { kind: "low", left_pct: 8, window: "7d", window_label: "week", reset_ms: 1 },
    spare: [{ account_id: "c1", label: "Claude1", provider_name: "Claude", owner: person("Ben Miller"), left_pct: 54, needs_sign_in: false },
      { account_id: "g1", label: "GLM Coding Plan", provider_name: "Zhipu", owner: person("Priya Raman"), left_pct: null, needs_sign_in: true }] };
  await open(page, fx);
  await page.getByRole("button", { name: /Group's spare tokens/ }).click();
  await check("accounts: low banner, spare tokens open");
  await page.getByRole("button", { name: /^Claude Max/ }).click();
  await check("accounts");
  await page.getByRole("tab", { name: /Asks/ }).click();
  await check("asks");
  await page.getByRole("button", { name: "Ask Kenji" }).click();
  await check("ask sheet");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Ask for tokens" }).click();
  await check("ask picker");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Settings" }).click();
  await check("settings");
  fx.me = { ...fx.me, group: null, group_state: "many" };
  await emit(page, "kc://refresh");
  await page.getByRole("button", { name: "Back" }).click();
  await check("more than one team");
  for (const step of [0, 1]) {
    await emit(page, "kc://status", { setup: true, server: step ? "https://keyconnect.example.com" : null, footer: "signed_out", footer_text: "Signed out", notices: [], pending_link: null });
    await check(`wizard ${step}`);
  }
});

test("12.32 view half: busy loopback port offers a code only for providers that support it", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  const prov = (id: string, name: string, device_code_fallback: boolean) =>
    ({ id, name, family: id, login: "browser", plan: "subscription", needs_weekly_budget: false, device_code_fallback });
  fx.providers = [prov("codex", "ChatGPT Plus", true), prov("other", "Other Plan", false)];
  await page.addInitScript(() => {
    (globalThis as any).kcReplies = { connect_login: (a: any) => {
      if (a.body.use_device_code) return { kind: "device", login_id: "l2", device: { verification_uri: "https://auth.openai.com/codex/device", user_code: "ABCD-EFGH", interval_s: 5, expires_in_s: 900 } };
      throw { message: "Port 1455 is in use by another program", port_busy: true, device_code: a.deviceCode };
    } };
  });
  await open(page, fx);
  for (const [name, offered] of [["Other Plan", false], ["ChatGPT Plus", true]] as const) {
    await page.getByRole("button", { name: "Connect", exact: true }).click();
    await page.getByRole("button", { name }).click();
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.getByRole("alert")).toHaveText("Port 1455 is in use by another program");
    await expect(page.getByRole("button", { name: "Use a code instead" })).toHaveCount(offered ? 1 : 0);
    if (!offered) await page.getByRole("button", { name: "Close" }).click();
  }
  await page.getByRole("button", { name: "Use a code instead" }).click();
  await expect(page.getByLabel("Device code")).toHaveText("ABCD-EFGH");
  const calls = await page.evaluate(() => (globalThis as any).kcCalls.filter((c: any) => c.cmd === "connect_login").map((c: any) => [c.args.body.use_device_code ?? false, c.args.deviceCode]));
  expect(calls).toEqual([[false, false], [false, true], [true, true]]);
});

test("unknown usage reads in words, never a bare question mark", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  fx.accounts = [own("a1", "Claude", { left_pct: null, windows: [] })];
  await open(page, fx);
  const card = page.locator(".card").filter({ hasText: "Claude" }).first();
  await expect(card.locator(".free")).toContainText("Not measured yet");
  await expect(page.getByText("Your account", { exact: true })).toBeVisible();
  await expect(page.locator("body")).not.toContainText("usage shows after your first request");
  await expect(page.locator("body")).not.toContainText("?%");
  await expect(page.locator(".free b", { hasText: /^\?$/ })).toHaveCount(0);
});

test("every window has its own bar and reset; an unknown window shows no percentage", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  const past = new Date(Date.now() - 20 * 3600e3).toISOString(); const later = new Date(Date.now() + 50 * 3600e3).toISOString();
  fx.accounts = [own("a1", "Claude1", { sharing_enabled: true, limit_pct: 70, left_pct: 79, windows: [
    { window: "5h", used_pct: 4, reset_at: new Date(Date.now() + 2 * 3600e3).toISOString(), known: true },
    { window: "7d", used_pct: 21, reset_at: later, known: true }] })];
  await open(page, fx);
  const card = page.locator(".card").filter({ hasText: "Claude1" }).first();
  await expect(card.getByRole("meter")).toHaveCount(2);
  await expect(card.getByText(/^5-hour · New tokens in /)).toBeVisible();
  await expect(card.getByText(/^Weekly · New tokens in /)).toBeVisible();
  await expect(card.getByText("Others stop at 70%")).toHaveCount(2);
  fx.accounts = [own("a1", "Claude1", { sharing_enabled: true, limit_pct: 70, left_pct: null, windows: [
    { window: "5h", used_pct: null, reset_at: past, known: false }, { window: "7d", used_pct: null, reset_at: past, known: false }] })];
  await open(page, fx);
  await expect(card.getByRole("meter")).toHaveCount(0);
  // same shape as a known card: each window keeps its name and an empty track; "Usage unknown" is said once, in the header
  await expect(card.getByText("5-hour", { exact: true })).toBeVisible();
  await expect(card.getByText("Weekly", { exact: true })).toBeVisible();
  await expect(card.locator(".bar.bar-unknown")).toHaveCount(2);
  await expect(card.getByText(/Usage unknown/)).toHaveCount(1);
  // not shared: the header has no unknown line, so each window says it
  fx.accounts = [own("a1", "Claude1", { sharing_enabled: false, left_pct: null, windows: [{ window: "5h", used_pct: null, reset_at: past, known: false }] })];
  await open(page, fx);
  await expect(card.getByText("5-hour · Usage unknown")).toBeVisible();
  await expect(card.locator(".bar.bar-unknown")).toHaveCount(1);
  await expect(card).not.toContainText("New tokens in 0 min");
  await expect(card).not.toContainText("% left");
  await expect(card).not.toContainText("Not measured yet");
});

test("settings rows: device name label and hint are not squeezed", async ({ page }, info) => {
  onlyDark(info.project.name);
  await open(page, fixtures());
  await page.getByRole("button", { name: "Settings" }).click();
  const title = page.getByText("Device name", { exact: true });
  await expect(title).toBeVisible();
  // the label is not truncated, the hint sits on at most 2 lines, the input spans the row
  expect(await title.evaluate((e) => e.scrollWidth <= e.clientWidth)).toBe(true);
  const hint = page.getByText("Shown in your devices list on the website from the next sign-in", { exact: true });
  const lh = parseFloat(await hint.evaluate((e) => getComputedStyle(e).lineHeight));
  expect((await hint.boundingBox())!.height).toBeLessThanOrEqual(2 * lh + 1);
  const input = page.getByRole("textbox", { name: "Device name" });
  const row = (await page.locator("#device-label").evaluate((e) => e.closest("label")!.getBoundingClientRect().width));
  expect((await input.boundingBox())!.width).toBeGreaterThan(row * 0.8);
});

test("settings: theme buttons stay on one line inside the control in every look", async ({ page }) => {
  await open(page, fixtures());
  for (const look of ["mac", "win", "gnome"]) {
    await emit(page, "kc://placed", { look, translucent: look !== "gnome" });
    await emit(page, "kc://go", "accounts");
    await page.getByRole("button", { name: "Settings" }).click();
    const seg = page.getByRole("group", { name: "Theme" });
    const box = (await seg.boundingBox())!;
    for (const name of ["System", "Light", "Dark", "High contrast"]) {
      const b = seg.getByRole("button", { name });
      const r = (await b.boundingBox())!;
      const lh = parseFloat(await b.evaluate((e) => getComputedStyle(e).lineHeight)) || 16;
      expect(await b.evaluate((e) => e.scrollWidth <= e.clientWidth), `${look} ${name} fits`).toBe(true);
      expect(await b.evaluate((e) => { const g = document.createRange(); g.selectNodeContents(e); return g.getBoundingClientRect().height; }), `${look} ${name} one line`).toBeLessThan(lh * 1.5);
      expect(r.x >= box.x && r.x + r.width <= box.x + box.width + 0.5 && r.y + r.height <= box.y + box.height + 0.5, `${look} ${name} inside`).toBe(true);
    }
  }
});

test("12.78 popover look per platform: every look passes axe in all three themes, Escape hides", async ({ page }) => {
  const fx = fixtures(); await open(page, fx);
  const axe = async (what: string) => {
    await page.waitForFunction(() => document.getAnimations().length === 0); // open animation done
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(r.violations.map((v) => `${what}: ${v.id} ${v.nodes.map((n) => n.target).join(",")}`)).toEqual([]);
  };
  for (const p of [{ look: "mac", translucent: true }, { look: "win", translucent: true }, { look: "win", translucent: false }, { look: "gnome", translucent: false }]) {
    await emit(page, "kc://placed", p);
    await expect(page.locator("html")).toHaveAttribute("data-look", p.look);
    await expect(page.locator("html")).toHaveAttribute("data-backdrop", p.translucent ? "translucent" : "opaque");
    // The page behind the view is transparent so the NSPopover material or Mica shows.
    expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe("rgba(0, 0, 0, 0)");
    await emit(page, "kc://go", "accounts");
    await expect(page.getByRole("tab", { name: /Accounts/ })).toBeVisible();
    await axe(`${p.look} accounts`);
    await page.getByRole("button", { name: "Settings" }).click();
    await axe(`${p.look} settings`);
  }
  await page.locator("body").press("Escape");
  expect(await page.evaluate(() => (globalThis as any).kcCalls.map((c: any) => c.cmd))).toContain("hide");
});

test("12.78 plain Linux window stays opaque and Escape keeps it open", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); await open(page, fx);
  await emit(page, "kc://placed", { look: "plain", translucent: false });
  expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).not.toBe("rgba(0, 0, 0, 0)");
  await page.locator("body").press("Escape");
  expect(await page.evaluate(() => (globalThis as any).kcCalls.map((c: any) => c.cmd))).not.toContain("hide");
});

// Connect sheet: every LiteLLM provider (subscription-accounts "Every LiteLLM provider is connectable", desktop-client
// "Connect a subscription"): search, two groups, "More providers" for multi-field setups, generated field forms.
const key = { name: "api_key", label: "API Key", kind: "secret", required: true, hint: null, options: null };
const provider = (id: string, name: string, login: string, o: Record<string, unknown> = {}) => ({
  id, name, family: id, login, plan: login === "api_key" ? "metered" : "subscription_window", sign_in_site: login === "browser" ? `${id}.example` : null,
  needs_weekly_budget: login === "api_key", device_code_fallback: false, generated: login === "api_key", straightforward: true,
  needs_base_url: false, key_hint: null, model_count: 3, fields: login === "api_key" ? [key] : [], ...o,
});
const catalog = () => [
  provider("claude", "Claude", "browser"), provider("copilot", "GitHub Copilot", "device"),
  provider("deepseek", "DeepSeek", "api_key", { generated: false }),
  provider("groq", "Groq", "api_key", { key_hint: "Your GROQ_API_KEY" }), provider("together_ai", "Together AI", "api_key"),
  provider("bedrock", "Amazon Bedrock", "api_key", { straightforward: false, fields: [
    { name: "aws_access_key_id", label: "AWS Access Key ID", kind: "secret", required: false, hint: null, options: null },
    { name: "aws_secret_access_key", label: "AWS Secret Access Key", kind: "secret", required: false, hint: null, options: null },
    { name: "aws_region_name", label: "AWS Region Name", kind: "text", required: false, hint: "For example us-east-1", options: null }] }),
  provider("vertex_ai", "Vertex AI", "api_key", { straightforward: false, fields: [
    { name: "vertex_project", label: "Vertex Project", kind: "text", required: true, hint: null, options: null },
    { name: "vertex_credentials", label: "Vertex Credentials", kind: "json", required: true, hint: null, options: null }] }),
  provider("ollama", "Ollama", "api_key", { straightforward: false, needs_base_url: true, fields: [
    { name: "api_base", label: "API Base", kind: "url", required: true, hint: "For example http://localhost:11434", options: null }] }),
];
const names = (page: Page, group: string) =>
  page.getByRole("group", { name: group }).getByRole("button").evaluateAll((bs) => bs.map((b) => b.lastChild?.textContent));

test("connect sheet: search filters both groups instantly, More providers, empty state", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); fx.providers = catalog(); await open(page, fx);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const q = page.getByRole("searchbox", { name: "Search providers" });
  await expect(q).toBeFocused();
  expect(await names(page, "Sign in with your plan")).toEqual(["Claude", "GitHub Copilot"]);
  expect(await names(page, "Use an API key")).toEqual(["DeepSeek", "Groq", "Together AI"]);
  await q.fill("gro");
  expect(await names(page, "Use an API key")).toEqual(["Groq"]);
  await expect(page.getByRole("group", { name: "Sign in with your plan" })).toHaveCount(0);
  await q.fill("bedrock");  // multi-field providers stay hidden until "More providers" is opened
  await expect(page.getByRole("status")).toHaveText("No provider matches 'bedrock'");
  await page.getByRole("button", { name: "More providers" }).click();
  expect(await names(page, "Use an API key")).toEqual(["Amazon Bedrock"]);
  await expect(page.getByRole("button", { name: "More providers" })).toHaveCount(0);
  await q.fill("");
  await page.keyboard.type("together_");  // by id too
  expect(await names(page, "Use an API key")).toEqual(["Together AI"]);
  await q.fill("zzz");
  await expect(page.getByRole("status")).toHaveText("No provider matches 'zzz'");
});

test("connect sheet: keyboard (focus on open, arrows, Enter, Escape clears then closes)", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); fx.providers = catalog(); await open(page, fx);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const q = page.getByRole("searchbox", { name: "Search providers" });
  await expect(q).toBeFocused();
  await page.keyboard.type("g");
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("button", { name: "GitHub Copilot" })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("button", { name: "Groq" })).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowUp");
  await expect(q).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(q).toHaveValue("");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.type("groq");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Connect Groq" })).toBeVisible();
  await expect(page.getByText("Your GROQ_API_KEY")).toBeVisible();
  await page.getByRole("button", { name: "Back" }).click();
  await expect(q).toBeFocused();
  await expect(q).toHaveValue("groq");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("connect sheet: a generated multi-field provider posts its LiteLLM fields", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); fx.providers = catalog(); await open(page, fx);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("button", { name: "More providers" }).click();
  await page.getByRole("button", { name: "Amazon Bedrock" }).click();
  await page.getByLabel("AWS Access Key ID (optional)").fill("AKIA1");
  await page.getByLabel("AWS Secret Access Key (optional)").fill("s3cr3t");
  await page.getByLabel("AWS Region Name (optional)").fill("eu-west-1");
  await expect(page.getByLabel("AWS Secret Access Key (optional)")).toHaveAttribute("type", "password");
  await page.getByLabel("Weekly budget in dollars").fill("50");
  const post = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/api/app/accounts"));
  await page.getByRole("button", { name: "Connect", exact: true }).last().click();
  const body = JSON.parse((await post).postData() || "{}");
  expect(body).toMatchObject({ provider_id: "bedrock", weekly_budget_usd: 50,
    fields: { aws_access_key_id: "AKIA1", aws_secret_access_key: "s3cr3t", aws_region_name: "eu-west-1" } });
  await expect(page.getByRole("status").filter({ hasText: "Amazon Bedrock connected" })).toBeVisible();
});

test("connect sheet passes axe in every theme (list, More providers, field forms)", async ({ page }) => {
  const fx = fixtures(); fx.providers = catalog(); await open(page, fx);
  const axe = async (what: string) => {
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(r.violations.map((v) => `${what}: ${v.id} ${v.nodes.map((n) => n.target).join(",")}`)).toEqual([]);
  };
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await axe("provider list");
  await page.getByRole("button", { name: "More providers" }).click();
  await page.getByRole("searchbox", { name: "Search providers" }).fill("nothing");
  await axe("empty search");
  await page.getByRole("searchbox", { name: "Search providers" }).fill("");
  for (const name of ["Vertex AI", "Ollama", "Groq"]) {
    await page.getByRole("button", { name, exact: true }).click();
    await axe(`${name} form`);
    await page.getByRole("button", { name: "Back" }).click();
  }
});

// Accounts tab feedback (subscription-accounts "Account names", "Several accounts of one provider", "Plan fee from the
// detected plan"; desktop-client "Your queue"): the name is the title, short queue text, no fee at connect.
const DASH = /\u2014/;

test("accounts: the name is the title, provider and plan under it, email for the owner; inline rename", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  fx.accounts = [own("a1", "Work", { plan_name: "Max", provider_email: "ben@claude.example" }), own("a2", "Claude 2")];
  await open(page, fx);
  await expect(page.locator(".section").first().locator(".card .title", { hasText: /^Work$/ })).toBeVisible();
  await expect(page.getByText("Claude · Max · ben@claude.example", { exact: true })).toBeVisible();
  await expect(page.getByText("Claude", { exact: true })).toBeVisible(); // "Claude 2": no plan, no email
  await page.getByRole("button", { name: "Rename Work" }).click();
  const box = page.getByRole("textbox", { name: "Account name" });
  await expect(box).toBeFocused();
  await expect(box).toHaveValue("Work");
  await page.keyboard.press("Escape"); // cancels the rename, keeps the popover
  await expect(box).toHaveCount(0);
  expect(await page.evaluate(() => (globalThis as any).kcCalls.map((c: any) => c.cmd))).not.toContain("hide");
  await page.getByRole("button", { name: "Rename Work" }).click();
  const patch = page.waitForRequest((r) => r.method() === "PATCH");
  await box.fill(" Home ");
  await box.press("Enter");
  const req = await patch;
  expect([new URL(req.url()).pathname, JSON.parse(req.postData() || "{}")]).toEqual(["/api/app/accounts/a1", { label: "Home" }]);
  await expect(page.getByTestId("saved-name-a1")).toHaveText("Saved"); // next to the name, no notification (9.4)
});

test("accounts: a refused rename keeps the box open with the server's message", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); fx.accounts = [own("a1", "Work"), own("a2", "Home")];
  fx.fail = { "PATCH /api/app/accounts/a1": 409 };
  await open(page, fx);
  await page.getByRole("button", { name: "Rename Work" }).click();
  await page.getByRole("textbox", { name: "Account name" }).fill("Home");
  await page.getByRole("textbox", { name: "Account name" }).press("Enter");
  await expect(page.getByRole("alert")).toHaveText("Something went wrong");
  await expect(page.getByRole("textbox", { name: "Account name" })).toHaveValue("Home");
});

test("queue: one short line and short subtitles, no em-dashes", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  const ends = new Date(Date.now() + 2 * 86400e3);
  const day = ends.toLocaleDateString("en-US", { weekday: "short" });
  fx.accounts = [own("a1", "Claude", { left_pct: null, windows: [] })];
  fx.gifts.received = [{ gift_id: "g1", account_id: "x1", account_label: "Work", provider_name: "Claude", giver: person("Ben Miller"), receiver: person("Ana Silva"),
    amount: "10", unit: "pct", window_label: "week", status: "active", left_pct: 80, used_pct: 20, reset_at: null, ends_at: ends.toISOString() },
  { gift_id: "g2", account_id: "x2", account_label: "ChatGPT", provider_name: "ChatGPT", giver: person("Priya Raman"), receiver: person("Ana Silva"),
    amount: "5", unit: "pct", window_label: "week", status: "active", left_pct: 80, used_pct: 20, reset_at: null, ends_at: null }];
  fx.queue = { items: [{ kind: "own", account_id: "a1" }, { kind: "gift", gift_id: "g1" }, { kind: "gift", gift_id: "g2" }, { kind: "spare" }] };
  await open(page, fx);
  const q = page.getByRole("list", { name: "Your queue" });
  await expect(page.getByText("Used top to bottom.", { exact: true })).toHaveCount(0);
  await expect(q.locator(".sub")).toHaveText(["Your account", `Gift from Ben · until ${day}`, "Gift from Priya", "0 accounts"]);
  await expect(q.locator(".title")).toHaveText(["Claude", "Work", "ChatGPT", "Group's spare tokens"]);
  const text = await page.locator(".window").innerText();
  expect(text).not.toContain("KeyConnect uses number 1 first");
  expect(text).not.toContain("usage shows after your first request");
  expect(text).not.toMatch(DASH);
});

test("connect sheet: a name instead of a fee; a second Claude shows the sign-out hint; same identity is named", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); fx.providers = catalog();
  fx.accounts = [own("a1", "Claude")];
  await page.addInitScript(() => {
    (globalThis as any).kcReplies = { connect_login: () => ({ status: "failed", message: "This Claude account is already connected as 'Claude'. To add another one, sign out of claude.ai in your browser first, or use another browser profile." }) };
  });
  await open(page, fx);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("button", { name: "Claude", exact: true }).click();
  await expect(page.getByText(/Monthly fee|fee/i)).toHaveCount(0);
  const name = page.getByRole("textbox", { name: "Name (optional)" });
  await expect(name).toHaveAttribute("placeholder", "Claude 2");
  await expect(page.getByText("To add another Claude account, sign out of claude.example in your browser first, or use another browser profile.", { exact: true })).toBeVisible();
  await name.fill("Work");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("alert")).toContainText("This Claude account is already connected as 'Claude'.");
  const bodies = await page.evaluate(() => (globalThis as any).kcCalls.filter((c: any) => c.cmd === "connect_login").map((c: any) => c.args.body));
  expect(bodies).toEqual([{ provider_id: "claude", label: "Work" }]);
  await page.getByRole("button", { name: "Back" }).click();
  await page.getByRole("button", { name: "GitHub Copilot" }).click(); // nothing of it connected: no hint
  await expect(page.getByText(/sign out of/)).toHaveCount(0);
  await expect(page.getByRole("textbox", { name: "Name (optional)" })).toHaveAttribute("placeholder", "GitHub Copilot");
  await page.getByRole("button", { name: "Back" }).click();
  await page.getByRole("button", { name: "Groq" }).click(); // dollar plans still need the weekly budget, never a fee
  await expect(page.getByLabel("Weekly budget in dollars")).toBeVisible();
  await expect(page.getByText(/fee/i)).toHaveCount(0);
});

// desktop-client "Sign-in outcome in the app", "Copy the sign-in link": the link for a private window while the
// browser sign-in runs; the real outcome stays in the sheet until dismissed, with "Try again"; success names the account.
test("connect sheet: copy the sign-in link, the outcome stays with Try again, success names the account", async ({ page, context }, info) => {
  onlyDark(info.project.name);
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const fx = fixtures(); fx.providers = catalog();
  fx.accounts = [own("a1", "Claude1")];
  await page.addInitScript(() => {
    (globalThis as any).kcReplies = { connect_login: () => new Promise((r) => { (globalThis as any).kcFinish = r; }) };
  });
  await open(page, fx);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("button", { name: "Claude", exact: true }).click();
  await page.getByRole("textbox", { name: "Name (optional)" }).fill("Claude2");
  await page.getByRole("button", { name: "Continue" }).click();
  const link = "https://claude.example/oauth/authorize?state=S";
  await emit(page, "kc://login-url", link);
  await expect(page.getByText("Signed in to claude.example with another account? Open this link in a private window.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Copy sign-in link" }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(link);
  await page.getByRole("button", { name: "Open browser" }).click();
  const opened = await page.evaluate(() => (globalThis as any).kcCalls.filter((c: any) => c.cmd === "open_page").map((c: any) => c.args));
  expect(opened).toEqual([{ page: "login", url: link }]);
  const msg = "This Claude account (bob@example.com) is already connected as 'Claude1'. To add another one, sign out of claude.example in your browser first, or use another browser profile.";
  await page.evaluate((m) => (globalThis as any).kcFinish({ status: "failed", message: m }), msg);
  await expect(page.getByRole("alert")).toHaveText(msg);
  await expect(page.getByRole("heading", { name: "Not connected" })).toBeVisible();
  await page.waitForTimeout(300);
  await expect(page.getByRole("alert")).toHaveText(msg); // stays until dismissed
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.evaluate(() => (globalThis as any).kcFinish({ status: "done", account_label: "Claude2", account_email: "ann@example.com" }));
  await expect(page.getByText("Connected as 'Claude2' (ann@example.com). Not shared until you choose.")).toBeVisible();
  await expect(page.locator(".sheet")).toHaveCount(0);
  const bodies = await page.evaluate(() => (globalThis as any).kcCalls.filter((c: any) => c.cmd === "connect_login").map((c: any) => c.args.body));
  expect(bodies).toEqual([{ provider_id: "claude", label: "Claude2" }, { provider_id: "claude", label: "Claude2" }]);
});

test("connect sheet: a device-code login shows the real outcome with the login the provider returned", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); fx.providers = catalog();
  fx.accounts = [own("a1", "GitHub Copilot")];
  const msg = "This GitHub Copilot account (octocat) is already connected as 'GitHub Copilot'.";
  fx.get = { "/api/app/logins/l9": { login_id: "l9", status: "failed", account_id: null, message: msg } };
  await page.clock.install();
  await page.addInitScript(() => {
    (globalThis as any).kcReplies = { connect_login: () => ({ kind: "device", login_id: "l9", device: { verification_uri: "https://github.com/login/device", user_code: "ABCD-1234", interval_s: 5 } }) };
  });
  await open(page, fx);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("button", { name: "GitHub Copilot", exact: true }).click();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByLabel("Device code")).toHaveText("ABCD-1234");
  await page.clock.runFor(6_000);
  await expect(page.getByRole("alert")).toHaveText(msg);
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
});

test("accounts: plan fee in the account settings, from the plan or the owner's", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  fx.accounts = [own("a1", "Claude", { plan_name: "Max", fee_usd: "100.00" }), own("a2", "Work", { fee_usd: "90.00", fee_by_owner: true })];
  await open(page, fx);
  await page.getByRole("button", { name: /^Claude/ }).first().click();
  const fee = page.getByRole("textbox", { name: "Plan fee per month (optional)" });
  await expect(fee).toHaveValue("");
  await expect(fee).toHaveAttribute("placeholder", "100.00");
  await expect(page.getByText("From your Max plan. Enter what you pay if it differs.", { exact: true })).toBeVisible();
  await fee.fill("80");
  const patch = page.waitForRequest((r) => r.method() === "PATCH");
  await fee.press("Enter"); // saves itself (9.4)
  expect(JSON.parse((await patch).postData() || "{}")).toEqual({ fee_usd: 80 });
  await page.getByRole("button", { name: /^Work/ }).first().click();
  const fee2 = page.locator("#fee-a2"); // both cards stay open: nothing closes on save
  await expect(fee2).toHaveValue("90.00");
  await fee2.fill("");
  const clear = page.waitForRequest((r) => r.method() === "PATCH");
  await fee2.blur();
  expect(JSON.parse((await clear).postData() || "{}")).toEqual({ fee_usd: null });
});

test("other people's accounts carry the provider under the name", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  fx.askable = [{ account_id: "k1", label: "Work", provider_name: "Claude", owner: person("Kenji Watanabe"), unit: "pct", window_label: "week", max_amount: "50", can_ask: true, reason: null, left_pct: 50 }];
  await open(page, fx);
  await page.getByRole("tab", { name: /Asks/ }).click();
  await expect(page.getByText("Kenji", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Ask for tokens" }).click();
  await expect(page.getByRole("dialog").getByText("Kenji · 50%", { exact: true })).toBeVisible();
});

// desktop-client "Popover numbers stay current" (test-plan F4305): reload every 60 s while shown, never while a sheet is open.
test("12.111 popover reloads its data every 60 s while shown, not while a sheet is open", async ({ page }, info) => {
  onlyDark(info.project.name);
  await page.clock.install();
  const fx = fixtures(); await open(page, fx);
  let reads = 0;
  await page.route("**/api/app/accounts", (r) => { reads += 1; return r.fallback(); });
  fx.accounts[0] = own("a1", "GLM Coding Plan", { windows: [win(80)], left_pct: 20 });
  await page.clock.runFor(50_000);
  expect(reads).toBe(0);
  await page.clock.runFor(15_000);
  await expect.poll(() => reads).toBe(1);
  await expect(page.getByText("20%").first()).toBeVisible();
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.clock.runFor(3 * 60_000);
  expect(reads).toBe(1);
  await page.keyboard.press("Escape");
  await page.clock.runFor(6_000);
  await expect.poll(() => reads).toBe(2);
});

// desktop-keep-login: the view starts before the shell's resume finishes, so the first status says setup.
const signedOut = { setup: true, signed_in: false, footer: "signed_out", footer_text: "Signed out", notices: [], pending_link: null };
const step = (page: Page) => page.locator('.steps [aria-current="step"]');

test("keep-login: a resumed session leaves the Sign in step for Accounts", async ({ page }) => {
  await open(page, fixtures(), signedOut);
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
  await emit(page, "kc://status", { ...signedOut, setup: false, signed_in: true, footer: "connected", footer_text: "Connected · keyconnect.example.com" });
  await expect(page.getByText("Claude Max", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toHaveCount(0);
  await expect(new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze().then((r) => r.violations)).resolves.toEqual([]);
});

test("keep-login: no session keeps the Sign in step with the keychain notice", async ({ page }) => {
  const notice = "Sign-in could not be read from the keychain yet. KeyConnect keeps trying; unlock the keychain or sign in.";
  await open(page, fixtures(), { ...signedOut, notices: [notice] });
  await expect(step(page)).toContainText("Sign in");
  await expect(page.getByRole("status").filter({ hasText: notice })).toBeVisible();
  await expect(new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze().then((r) => r.violations)).resolves.toEqual([]);
});

test("keep-login: status pushes never move a rerun of setup", async ({ page }, info) => {
  onlyDark(info.project.name);
  await open(page, fixtures(), { setup: false, signed_in: true });
  await expect(page.getByText("Claude Max", { exact: true })).toBeVisible();
  // Run setup again while signed in: the wizard starts at Server and stays there on footer updates.
  await page.getByRole("button", { name: "Settings" }).click();
  await page.getByRole("button", { name: /Run setup again/ }).click();
  await emit(page, "kc://status", { ...signedOut, signed_in: true, footer: "connected" });
  await expect(step(page)).toContainText("Server");
  await emit(page, "kc://status", { ...signedOut, signed_in: true, footer: "reconnecting" });
  await expect(step(page)).toContainText("Server");
});

test("keep-login: the sign-in in progress is not interrupted by its own status push", async ({ page }, info) => {
  onlyDark(info.project.name);
  await page.addInitScript(() => { (globalThis as any).kcReplies = { sign_in: () => new Promise(() => {}) }; });
  await open(page, fixtures(), signedOut);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Finish in your browser" })).toBeVisible();
  await emit(page, "kc://status", { ...signedOut, signed_in: true });
  await expect(page.getByRole("heading", { name: "Finish in your browser" })).toBeVisible();
});

/* ---------- ask-in-app (desktop-client "Ask picker" .. "More than one team without a home") ---------- */
const shared = (id: string, label: string, owner: string, left: number | null, o: Record<string, unknown> = {}) => ({
  account_id: id, label, provider_name: "Claude", owner: person(owner), unit: "pct", window_label: "every week", max_amount: "50",
  can_ask: true, reason: null, left_pct: left ?? 0, group_name: null, ask_only: false, ...o,
});
const soNeedsSignIn = { can_ask: false, reason: "Needs sign-in" };
const inPool = (id: string, label: string, owner: string, left: number | null) =>
  ({ account_id: id, label, provider_name: "Claude", owner: person(owner), left_pct: left, needs_sign_in: left === null });
const asksTab = (page: Page) => page.getByRole("tab", { name: /Asks/ }).click();

test("asks tab: ask list first with Ask, Signed out and + Ask; empty sections hidden; not on Accounts", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  fx.askable = [shared("c1", "Claude1", "Ben Miller", 54), shared("gl", "GLM Coding Plan", "Priya Raman", null, soNeedsSignIn)];
  await open(page, fx);
  await expect(page.getByText("Ask someone in platform")).toHaveCount(0);
  await asksTab(page);
  await expect(page.locator(".section-head h2").first()).toHaveText("Ask someone in platform");
  await expect(page.getByRole("button", { name: "Ask Ben" })).toBeVisible();
  await expect(page.locator(".card", { hasText: "GLM Coding Plan" }).locator(".badge")).toHaveText("Signed out");
  await expect(page.getByRole("button", { name: "Ask for tokens" })).toBeEnabled();
  await expect(page.getByRole("heading", { name: "People asking you" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "You asked" })).toHaveCount(0);
  fx.askable = [];
  await emit(page, "kc://refresh");
  await expect(page.getByText("Nobody in platform is sharing yet.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Ask for tokens" })).toHaveCount(0);
});

test("ask picker: search by name, owner or provider; signed out disabled; pick, Back keeps the search, Send", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  fx.askable = [shared("gl", "GLM Coding Plan", "Priya Raman", null, { ...soNeedsSignIn, provider_name: "Zhipu" }), shared("ge", "Gemini", "Kenji Watanabe", 30, { provider_name: "Google" }),
    shared("c1", "Claude1", "Ben Miller", 54), shared("gt", "GPT Team", "Kenji Watanabe", 41, { provider_name: "OpenAI" })];
  await open(page, fx);
  await asksTab(page);
  await page.getByRole("button", { name: "Ask for tokens" }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet.getByRole("heading", { name: "Ask for tokens" })).toBeVisible();
  await expect(sheet.getByRole("heading", { name: "Shared with you · 4" })).toBeVisible();
  const picks = sheet.locator("[data-pick]:visible .title");
  await expect(picks).toHaveText(["Claude1", "GPT Team", "Gemini", "GLM Coding Plan"]);
  await expect(sheet.getByRole("button", { name: /GLM Coding Plan/ })).toBeDisabled();
  await expect(sheet.getByText("Priya · signed out", { exact: true })).toBeVisible();
  const q = sheet.getByRole("searchbox", { name: "Search accounts" });
  await expect(q).toHaveAttribute("placeholder", "Account, owner or provider");
  await q.fill("kenji"); await expect(picks).toHaveText(["GPT Team", "Gemini"]);
  await q.fill("openai"); await expect(picks).toHaveText(["GPT Team"]);
  await q.fill("zzz"); await expect(sheet.getByText("No shared account matches", { exact: true })).toBeVisible();
  await q.fill("claude");
  await sheet.getByRole("button", { name: /Claude1/ }).click();
  await expect(sheet.getByRole("heading", { name: "Ask Ben" })).toBeVisible();
  for (const t of ["Every week", "How long", "Message (optional)"]) await expect(sheet.getByText(t, { exact: true })).toBeVisible();
  await expect(sheet.getByText(/you get this much fresh/)).toHaveCount(0);
  await sheet.getByRole("button", { name: "Back" }).click();
  await expect(sheet.getByRole("searchbox", { name: "Search accounts" })).toHaveValue("claude");
  await sheet.getByRole("button", { name: /Claude1/ }).click();
  await sheet.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("Sent. Ben gets a notification.")).toBeVisible();
  expect(fx.writes).toContain("POST /api/app/asks");
});

test("spare tokens open to their accounts; Bob with nothing sees them with Ask for tokens and Connect", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  fx.queue = { items: [{ kind: "own", account_id: "a1" }, { kind: "spare" }], spare: [inPool("c1", "Claude1", "Ben Miller", 54), inPool("gl", "GLM Coding Plan", "Priya Raman", null)], low: null };
  await open(page, fx);
  const spare = page.getByRole("button", { name: /Group's spare tokens/ });
  await expect(spare).toContainText("2 accounts");
  await spare.click();
  const pool = page.getByRole("list", { name: "In the group's spare tokens" });
  await expect(pool.locator("li").first()).toContainText("Claude1");
  await expect(pool.locator("li").first()).toContainText("Ben");
  await expect(pool.locator("li").first()).toContainText("54%for platform");
  await expect(pool.locator("li").nth(1)).toContainText("Signed out");
  fx.accounts = [];
  await emit(page, "kc://refresh");
  await expect(page.getByRole("list", { name: "In the group's spare tokens" }).getByText("Claude1")).toBeVisible();
  await expect(page.getByRole("button", { name: "Ask for tokens" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Connect account" })).toBeVisible();
  await expect(page.getByText("No accounts yet.", { exact: true })).toHaveCount(0);
  fx.queue = { items: [{ kind: "spare" }], spare: [], low: null };
  await emit(page, "kc://refresh");
  await expect(page.getByText("No accounts yet.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Ask for tokens" })).toBeVisible();
});

test("running low: banner with Ask and dismiss until the reset; out adds nothing", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  fx.askable = [shared("c1", "Claude1", "Ben Miller", 54)];
  fx.queue = { items: [{ kind: "own", account_id: "a1" }, { kind: "spare" }], spare: [], low: { kind: "low", left_pct: 8, window: "7d", window_label: "week", reset_ms: 1000 } };
  await open(page, fx);
  const banner = page.locator(".notice.low");
  await expect(banner).toHaveText(/8% left this week/);
  await banner.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByRole("dialog").getByRole("heading", { name: "Ask for tokens" })).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "Accounts" }).click();
  await page.locator(".notice.low").getByRole("button", { name: "Dismiss" }).click();
  await expect(page.locator(".notice.low")).toHaveCount(0);
  fx.queue.low.left_pct = 5;
  await emit(page, "kc://refresh");
  await expect(page.locator(".notice.low")).toHaveCount(0);
  fx.queue.low = { kind: "low", left_pct: 12, window: "7d", window_label: "week", reset_ms: 2000 };
  await emit(page, "kc://refresh");
  await expect(page.locator(".notice.low")).toHaveText(/12% left this week/);
  fx.queue.low = { kind: "out", left_pct: 0, window: "7d", window_label: "week", reset_ms: 3000 };
  await emit(page, "kc://refresh");
  await expect(page.locator(".notice.low")).toHaveCount(0);
});

test("big team: top 3 and See all 23, the picker sorted by room; spare tokens 3 and 20 more read-only", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  fx.askable = Array.from({ length: 23 }, (_, i) => shared(`s${i}`, `Account ${i}`, `Person${i} X`, i * 2));
  fx.queue = { items: [{ kind: "own", account_id: "a1" }, { kind: "spare" }], spare: Array.from({ length: 23 }, (_, i) => inPool(`p${i}`, `Pool ${i}`, `Owner${i} Y`, 50 - i)), low: null };
  await open(page, fx);
  await page.getByRole("button", { name: /Group's spare tokens/ }).click();
  const pool = page.getByRole("list", { name: "In the group's spare tokens" });
  await expect(pool.locator("li .title")).toHaveText(["Pool 0", "Pool 1", "Pool 2"]);
  await page.getByRole("button", { name: "20 more" }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet.getByRole("heading", { name: "Group's spare tokens" })).toBeVisible();
  await expect(sheet.locator(".provider-pick > *")).toHaveCount(23);
  await expect(sheet.locator("[data-action]").filter({ hasText: "Pool" })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await asksTab(page);
  await expect(page.locator(".section").first().locator(".card .title")).toHaveText(["Account 22", "Account 21", "Account 20"]);
  await page.getByRole("button", { name: "See all 23" }).click();
  await expect(sheet.getByRole("heading", { name: "Shared with you · 23" })).toBeVisible();
  await expect(sheet.locator("[data-pick] .title").first()).toHaveText("Account 22");
});

test("ask-only teams: own section after Shared with you; search reaches it; never in the spare tokens", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  fx.askable = [shared("c1", "Claude1", "Ben Miller", 54), shared("gt", "GPT Team", "Kenji Watanabe", 41, { group_name: "design", ask_only: true, provider_name: "OpenAI" })];
  fx.queue = { items: [{ kind: "spare" }], spare: [inPool("c1", "Claude1", "Ben Miller", 54)], low: null };
  await open(page, fx);
  await expect(page.getByText("GPT Team")).toHaveCount(0);
  await asksTab(page);
  await page.getByRole("button", { name: "Ask for tokens" }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet.locator("h3")).toHaveText(["Shared with you · 1", "design · ask only"]);
  await sheet.getByRole("searchbox", { name: "Search accounts" }).fill("kenji");
  await expect(sheet.locator("h3")).toHaveText(["design · ask only"]);
});

test("more than one team or none: explained, nothing to ask, no group routes", async ({ page }, info) => {
  onlyDark(info.project.name);
  for (const [state, text] of [["many", "You're in more than one team"], ["none", "You're not in a team"]] as const) {
    const fx = fixtures(); fx.reads = [];
    fx.me = { ...fx.me, group: null, group_state: state };
    await open(page, fx);
    await expect(page.getByText(text, { exact: true })).toBeVisible();
    await expect(page.getByText("Sharing is off until your admin sets one team as home.", { exact: true })).toBeVisible();
    await expect(page.getByRole("list", { name: "Your queue" })).toHaveCount(0);
    await asksTab(page);
    await expect(page.getByRole("button", { name: "Ask for tokens" })).toHaveCount(0);
    expect(fx.reads.filter((p) => ["/api/app/accounts", "/api/app/gifts", "/api/app/queue", "/api/app/group/accounts", "/api/app/asks"].includes(p))).toEqual([]);
  }
});

test("Running low switch in Settings saves the notification setting", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures(); await open(page, fx);
  await page.getByRole("button", { name: "Settings" }).click();
  const sw = page.getByRole("checkbox", { name: "Running low" });
  await expect(sw).toBeChecked();
  await sw.click();
  await expect.poll(() => fx.writes).toContain("PUT /api/app/me/notifications");
});

/* ---------- keep-server-on-sign-in (mockups/local-and-accounts A1, B1, B4, B5) ---------- */
const LOCAL = { server: "https://kc.localhost:8443", host: "kc.localhost" };
const afterSignOut = { setup: true, signed_in: false, onboarded: true, ...LOCAL, footer: "signed_out", footer_text: "Signed out", pending_link: null };
const shell = (page: Page, cmd: string) => page.evaluate((c) => (globalThis as any).kcCalls.filter((x: any) => x.cmd === c).map((x: any) => x.args), cmd);
const axeClean = async (page: Page, what: string) => {
  await page.waitForFunction(() => document.getAnimations().filter((a) => a.effect?.getTiming().iterations !== Infinity).length === 0);
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(r.violations.map((v) => `${what}: ${v.id}`)).toEqual([]);
};

test("B4 first run not finished keeps the wizard", async ({ page }, info) => {
  onlyDark(info.project.name);
  await open(page, fixtures(), { ...afterSignOut, onboarded: false });
  await expect(page.locator('.steps [aria-current="step"]')).toContainText("Sign in");
  await expect(page.getByRole("heading", { name: "Sign in to KeyConnect" })).toHaveCount(0);
});

/* ---------- desktop-remember-servers (mockups/remember-servers A1-A5) ---------- */
const row = (id: string, name: string | null, host: string, o: Record<string, unknown> = {}) => ({ id, name, host, active: false, ended: false, ...o });
const BEN = row("ben", "Ben Miller", "kc.localhost", { active: true });
const BEN_B = row("ben-b", "Ben Miller", "keyconnect.example.com");
const PRIYA = row("priya", "Priya Raman", "kc.localhost", { ended: true });
const signedIn = { ...LOCAL, setup: false, signed_in: true, onboarded: true, footer_text: "Connected · kc.localhost" };
const settings = async (page: Page) => { await page.getByRole("button", { name: "Settings" }).click(); return page.locator(".card").filter({ has: page.getByRole("button", { name: "Add account" }) }); };

test("A1 Settings: one account list with Add account and Sign out, no other account controls", async ({ page }) => {
  await open(page, fixtures(), { ...signedIn, accounts: [BEN, BEN_B, PRIYA] });
  const card = await settings(page);
  await expect(card.locator(".acct")).toHaveCount(3);
  const active = card.locator('.acct[aria-current="true"]');
  await expect(active).toContainText("Ben Miller");
  await expect(active).toContainText("kc.localhost");
  await expect(card.getByRole("button", { name: /Ben Miller keyconnect\.example\.com/ })).toBeVisible();
  await expect(card.getByRole("button", { name: /Priya Raman kc\.localhost Sign in/ })).toBeVisible();
  await expect(card.getByRole("button", { name: "Sign out" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Sign in as someone else/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Change server" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Sign out/ })).toHaveCount(1);
  await axeClean(page, "account list");
  await page.evaluate(() => { (globalThis as any).kcReplies = { switch_account: async () => ({ ok: true }) }; });
  await card.getByRole("button", { name: /keyconnect\.example\.com/ }).click();
  expect(await shell(page, "switch_account")).toEqual([{ id: "ben-b" }]);
  await expect(page.getByRole("tab", { name: /Accounts/ })).toHaveAttribute("aria-selected", "true");
});

test("A1b one server, one account: the user with the server as small text", async ({ page }, info) => {
  onlyDark(info.project.name);
  await open(page, fixtures(), { ...signedIn, accounts: [BEN] });
  const card = await settings(page);
  await expect(card.locator(".acct")).toHaveCount(1);
  await expect(card.locator(".acct .title")).toHaveText("Ben Miller");
  await expect(card.locator(".acct .sub")).toHaveText("kc.localhost");
  await expect(page.getByLabel("Server", { exact: true })).toHaveCount(0);
});

test("A1 an account whose name is not known yet shows Your account", async ({ page }, info) => {
  onlyDark(info.project.name);
  await open(page, fixtures(), { ...signedIn, accounts: [row("old", null, "kc.localhost", { active: true })] });
  const card = await settings(page);
  await expect(card.locator(".acct .title")).toHaveText("Your account");
});

test("A2 Add account: same server by default, Other server only on request, Sign in is fresh", async ({ page }) => {
  await page.addInitScript(() => { (globalThis as any).kcReplies = { sign_in: () => new Promise(() => {}) }; });
  await open(page, fixtures(), { ...signedIn, accounts: [BEN] });
  await (await settings(page)).getByRole("button", { name: "Add account" }).click();
  await expect(page.getByRole("heading", { name: "Add account" })).toBeVisible();
  await expect(page.getByText("kc.localhost")).toBeVisible();
  await expect(page.getByLabel("Server", { exact: true })).toHaveCount(0);
  await axeClean(page, "add account");
  await page.getByRole("button", { name: "Other server" }).click();
  const field = page.getByLabel("Server", { exact: true });
  await expect(field).toHaveValue("https://kc.localhost:8443");
  await expect(field).toBeFocused();
  const go = page.getByRole("button", { name: "Sign in" });
  await page.getByRole("button", { name: "Clear server" }).click();
  await expect(go).toBeDisabled();
  await field.fill("other.example.org");
  await expect(go).toBeEnabled();
  await axeClean(page, "other server");
  await go.click();
  expect(await shell(page, "sign_in")).toEqual([{ fresh: true, address: "other.example.org" }]);
  await expect(page.getByRole("dialog", { name: "Finish in your browser" })).toBeVisible();
  await page.getByRole("button", { name: "Cancel" }).click();
  expect((await shell(page, "sign_in_cancel")).length).toBe(1);
  await expect(page.getByText("Ben Miller", { exact: true })).toBeVisible();
});

test("A2 Add account on the same server, then back as Priya", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  await page.addInitScript(() => { (globalThis as any).kcReplies = { sign_in: async () => null }; });
  await open(page, fx, { ...signedIn, accounts: [BEN] });
  await (await settings(page)).getByRole("button", { name: "Add account" }).click();
  fx.me = { ...fx.me, user_id: "u-priya", name: "Priya Raman", email: "priya@example.com" };
  await page.getByRole("button", { name: "Sign in" }).click();
  expect(await shell(page, "sign_in")).toEqual([{ fresh: true }]);
  await expect(page.getByRole("status").filter({ hasText: "Signed in as Priya Raman" })).toBeVisible();
  await expect(page.getByRole("tab", { name: /Accounts/ })).toHaveAttribute("aria-selected", "true");
});

test("A2 Add account Back keeps the account and starts nothing", async ({ page }, info) => {
  onlyDark(info.project.name);
  await open(page, fixtures(), { ...signedIn, accounts: [BEN] });
  await (await settings(page)).getByRole("button", { name: "Add account" }).click();
  await page.getByRole("button", { name: "Back" }).click();
  await expect(page.getByRole("button", { name: "Add account" })).toBeVisible();
  expect(await shell(page, "sign_in")).toEqual([]);
});

test("A3 signed out with remembered accounts: pick one or add one", async ({ page }) => {
  await page.addInitScript(() => { (globalThis as any).kcReplies = { switch_account: async () => ({ ok: true }) }; });
  await open(page, fixtures(), { ...afterSignOut, accounts: [{ ...BEN_B }, PRIYA] });
  await expect(page.getByRole("heading", { name: "Sign in to KeyConnect" })).toBeVisible();
  await expect(page.locator(".acct")).toHaveCount(2);
  await expect(page.locator('.acct[aria-current="true"]')).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Add account" })).toBeVisible();
  await expect(page.locator(".steps")).toHaveCount(0);
  await axeClean(page, "signed out with accounts");
  await page.getByRole("button", { name: /keyconnect\.example\.com/ }).click();
  expect(await shell(page, "switch_account")).toEqual([{ id: "ben-b" }]);
});

test("A3b signed out with nothing remembered: server as small text, Sign in, Other server", async ({ page }) => {
  await open(page, fixtures(), { ...afterSignOut, accounts: [] });
  await expect(page.getByRole("heading", { name: "Sign in to KeyConnect" })).toBeVisible();
  await expect(page.getByText("kc.localhost")).toBeVisible();
  await expect(page.getByRole("button", { name: "Other server" })).toBeVisible();
  await expect(page.getByLabel("Server", { exact: true })).toHaveCount(0);
  await expect(page.locator(".steps")).toHaveCount(0);
  await axeClean(page, "signed out, nothing remembered");
  await page.evaluate(() => { (globalThis as any).kcReplies = { sign_in: async () => { (globalThis as any).kcBridge.emit("kc://status", { setup: false, signed_in: true, onboarded: true, server: "https://kc.localhost:8443", host: "kc.localhost", footer: "connected", footer_text: "Connected · kc.localhost", notices: [], pending_link: null, accounts: [] }); return null; } }; });
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("tab", { name: /Accounts/ })).toHaveAttribute("aria-selected", "true");
  expect(await shell(page, "sign_in")).toEqual([{ fresh: false }]);
});

test("A3b Other server on the signed-out screen signs in there", async ({ page }, info) => {
  onlyDark(info.project.name);
  await page.addInitScript(() => { (globalThis as any).kcReplies = { sign_in: () => Promise.reject(new Error("There is no KeyConnect server at this address.")) }; });
  await open(page, fixtures(), { ...afterSignOut, accounts: [] });
  await page.getByRole("button", { name: "Other server" }).click();
  await page.getByLabel("Server", { exact: true }).fill("other.example.org");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  expect(await shell(page, "sign_in")).toEqual([{ fresh: true, address: "other.example.org" }]);
  await expect(page.getByRole("alert")).toHaveText("There is no KeyConnect server at this address.");
  await page.getByRole("button", { name: "Back" }).click();
  await expect(page.getByLabel("Server", { exact: true })).toHaveCount(0);
});

test("A5 ended account: Finish in your browser offers Remove account", async ({ page }) => {
  await page.addInitScript(() => { (globalThis as any).kcReplies = { switch_account: async () => ({ signin: true }), sign_in: () => new Promise(() => {}) }; });
  await open(page, fixtures(), { ...signedIn, accounts: [BEN, PRIYA] });
  const card = await settings(page);
  await card.getByRole("button", { name: /Priya Raman/ }).click();
  const dialog = page.getByRole("dialog", { name: "Finish in your browser" });
  await expect(dialog).toContainText("Priya Raman · kc.localhost");
  expect(await shell(page, "sign_in")).toEqual([{ account: "priya", fresh: true }]);
  await axeClean(page, "remove account");
  await dialog.getByRole("button", { name: "Remove account" }).click();
  expect((await shell(page, "sign_in_cancel")).length).toBe(1);
  expect(await shell(page, "remove_account")).toEqual([{ id: "priya" }]);
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("A4 Open in app link while signed in: the account there, No / Switch, no setup steps", async ({ page }) => {
  await page.addInitScript(() => { (globalThis as any).kcReplies = { answer_link: async () => ({ ok: true }) }; });
  const link = { kind: "switch", host: "keyconnect.example.com", text: "Switch to keyconnect.example.com?", accounts: [BEN_B] };
  await open(page, fixtures(), { ...signedIn, accounts: [BEN, BEN_B], pending_link: link });
  await expect(page.getByRole("heading", { name: "Switch to keyconnect.example.com?" })).toBeVisible();
  await expect(page.locator(".acct")).toContainText("Ben Miller");
  await expect(page.locator(".steps")).toHaveCount(0);
  await expect(page.getByText("KeyConnect connects only after you confirm.")).toHaveCount(0);
  await axeClean(page, "switch prompt");
  await page.getByRole("button", { name: "Switch" }).click();
  expect(await shell(page, "answer_link")).toEqual([{ yes: true }]);
});

test("A4 several accounts on the linked server: pick one", async ({ page }, info) => {
  onlyDark(info.project.name);
  const two = [BEN_B, row("ana-b", "Ana Silva", "keyconnect.example.com")];
  const link = { kind: "switch", host: "keyconnect.example.com", text: "Switch to keyconnect.example.com?", accounts: two };
  await open(page, fixtures(), { ...signedIn, accounts: [BEN, ...two], pending_link: link });
  await expect(page.getByRole("button", { name: "Switch", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: /Ana Silva/ }).click();
  expect(await shell(page, "answer_link")).toEqual([{ yes: true, account: "ana-b" }]);
});

test("A4 a link to a server with no account starts the sign-in there over the current account", async ({ page }, info) => {
  onlyDark(info.project.name);
  await page.addInitScript(() => { (globalThis as any).kcReplies = { answer_link: async () => ({ signin: "https://other.example.org" }), sign_in: () => new Promise(() => {}) }; });
  const link = { kind: "switch", host: "other.example.org", text: "Switch to other.example.org?", accounts: [] };
  await open(page, fixtures(), { ...signedIn, accounts: [BEN], pending_link: link });
  await page.getByRole("button", { name: "Switch" }).click();
  expect(await shell(page, "sign_in")).toEqual([{ address: "https://other.example.org", fresh: true }]);
});

test("A4 a linked account whose sign-in ended starts that account's sign-in", async ({ page }, info) => {
  onlyDark(info.project.name);
  await page.addInitScript(() => { (globalThis as any).kcReplies = { answer_link: async () => ({ signin: "https://keyconnect.example.com", account: "ben-b" }), sign_in: () => new Promise(() => {}) }; });
  const link = { kind: "switch", host: "keyconnect.example.com", text: "Switch to keyconnect.example.com?", accounts: [{ ...BEN_B, ended: true }] };
  await open(page, fixtures(), { ...signedIn, accounts: [BEN, { ...BEN_B, ended: true }], pending_link: link });
  await page.getByRole("button", { name: "Switch" }).click();
  expect(await shell(page, "sign_in")).toEqual([{ account: "ben-b", fresh: true }]);
  await emit(page, "kc://status", { ...signedIn, accounts: [BEN, { ...BEN_B, ended: true }], pending_link: null }); // the shell clears the link
  await expect(page.getByRole("dialog", { name: "Finish in your browser" })).toContainText("Ben Miller · keyconnect.example.com");
});

test("Sign out names the account on screen", async ({ page }, info) => {
  onlyDark(info.project.name);
  await open(page, fixtures(), { ...signedIn, accounts: [BEN, BEN_B] });
  await (await settings(page)).getByRole("button", { name: "Sign out" }).click();
  expect(await shell(page, "sign_out")).toEqual([{ account: "ben" }]);
});

test("Run setup again keeps the server in the wizard", async ({ page }, info) => {
  onlyDark(info.project.name);
  await open(page, fixtures(), { ...signedIn, accounts: [BEN] });
  await page.getByRole("button", { name: "Settings" }).click();
  await page.getByRole("button", { name: /Run setup again/ }).click();
  await expect(page.getByLabel("Server address")).toHaveValue("https://kc.localhost:8443");
});

test("A1 first run: KeyConnect on this computer fills the address, nothing connects", async ({ page }) => {
  await page.addInitScript(() => { (globalThis as any).kcReplies = { local_server: async () => "https://kc.localhost:8443" }; });
  await open(page, fixtures(), { setup: true, server: null, signed_in: false, onboarded: false, pending_link: null });
  const card = page.locator(".card").filter({ hasText: "KeyConnect on this computer" });
  await expect(card).toContainText("kc.localhost · certificate trusted");
  const use = card.getByRole("button", { name: "Use it" });
  await expect(use).not.toHaveClass(/primary/);
  await expect(page.getByRole("button", { name: "Continue" })).toHaveClass(/primary/);
  await expect(page.getByLabel("Server address")).toHaveValue("");
  await axeClean(page, "local server");
  await use.click();
  await expect(page.getByLabel("Server address")).toHaveValue("https://kc.localhost:8443");
  await page.getByLabel("Server address").fill("keyconnect.example.com");
  await expect(page.getByLabel("Server address")).toHaveValue("keyconnect.example.com");
  expect(await shell(page, "local_server")).toHaveLength(1);
  expect(await shell(page, "check_server")).toEqual([]);
  expect(await shell(page, "sign_in")).toEqual([]);
});

test("A1 no local server, a stored server or a pending link: no card, no probe", async ({ page }, info) => {
  onlyDark(info.project.name);
  await page.addInitScript(() => { (globalThis as any).kcReplies = { local_server: async () => null }; });
  await open(page, fixtures(), { setup: true, server: null, signed_in: false, pending_link: null });
  await expect(page.getByRole("heading", { name: "Connect to your server" })).toBeVisible();
  await expect(page.getByText("KeyConnect on this computer")).toHaveCount(0);
  expect(await shell(page, "local_server")).toHaveLength(1);
  for (const st of [{ setup: true, server: null, pending_link: { kind: "confirm", host: "keyconnect.example.com", text: "Connect to keyconnect.example.com?" } },
    { setup: true, server: "https://keyconnect.example.com", host: "keyconnect.example.com", signed_in: false, onboarded: false, pending_link: null }]) {
    await open(page, fixtures(), st);
    await page.waitForTimeout(200);
    expect(await shell(page, "local_server")).toEqual([]);
  }
});

// fix-linux-desktop-issues 4.0 / desktop-client "Keychain write fails": the shell finishes the sign-in memory-only and
// pushes the notice; the view leaves "Finish in your browser", is signed in and shows it.
const NOT_REMEMBERED = "Sign-in cannot be remembered on this computer. You will sign in at each start.";
test("Linux: a failed keychain write ends signed in with the cannot-be-remembered notice", async ({ page }) => {
  await page.addInitScript((notice) => { (globalThis as any).kcReplies = { sign_in: async () => {
    await new Promise((r) => setTimeout(r, 300)); // the browser round trip
    (globalThis as any).kcBridge.emit("kc://status", { setup: false, signed_in: true, onboarded: true, server: "https://kc.localhost:8443", host: "kc.localhost", footer: "connected", footer_text: "Connected · kc.localhost", notices: [notice], pending_link: null, accounts: [] });
    return null;
  } }; }, NOT_REMEMBERED);
  await open(page, fixtures(), { ...afterSignOut, accounts: [] });
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Finish in your browser" })).toBeVisible();
  await expect(page.getByRole("tab", { name: /Accounts/ })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("heading", { name: "Finish in your browser" })).toHaveCount(0);
  await expect(page.getByRole("status").filter({ hasText: NOT_REMEMBERED })).toBeVisible();
  await axeClean(page, "signed in, not remembered");
});

// easy-first-sign-in: the installer's name carried the server's address. One screen, one click, nothing contacted before
// the click, no questions after the sign-in; the optional choices stay in Settings.
const OFFER = { setup: true, server: null, host: "", suggested: "https://kc.example.com:8443", signed_in: false, onboarded: false, footer: "signed_out", footer_text: "Signed out", notices: [], pending_link: null, accounts: [] };
const CONNECTED = { ...OFFER, setup: false, suggested: null, signed_in: true, onboarded: true, server: "https://kc.example.com:8443", host: "kc.example.com", footer: "connected", footer_text: "Connected · kc.example.com" };
const signsIn = (page: Page) => page.addInitScript((connected) => { (globalThis as any).kcReplies = { sign_in: async () => {
  await new Promise((r) => setTimeout(r, 300)); // the browser round trip
  (globalThis as any).kcBridge.emit("kc://status", connected);
  return null;
} }; }, CONNECTED);

for (const [look, place] of [["mac", "menu bar"], ["win", "system tray"], ["gnome", "system tray"], ["plain", "system tray"]]) {
  test(`first sign-in, ${look} look: setup done says ${place}`, async ({ page }) => {
    await signsIn(page);
    await open(page, fixtures(), { ...OFFER, placed: { look, translucent: false } });
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.getByText(`Setup done. KeyConnect is in the ${place}.`)).toBeVisible();
  });
}

test("first sign-in: the installer's server, one click to Connected", async ({ page }) => {
  await signsIn(page);
  await open(page, fixtures(), OFFER);
  await expect(page.getByRole("heading", { name: "Sign in to KeyConnect" })).toBeVisible();
  await expect(page.getByText("kc.example.com:8443", { exact: true })).toBeVisible();
  await expect(page.locator(".steps")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toHaveClass(/primary/);
  await axeClean(page, "first sign-in");
  expect(await page.evaluate(() => (globalThis as any).kcCalls.map((c: any) => c.cmd).filter((c: string) => c !== "status"))).toEqual([]);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Finish in your browser" })).toBeVisible();
  await axeClean(page, "first sign-in, waiting");
  await expect(page.getByTestId("footer")).toHaveText("Connected · kc.example.com");
  await expect(page.getByText("Setup done. KeyConnect is in the system tray.")).toBeVisible();
  expect(await shell(page, "sign_in")).toEqual([{ fresh: false, address: "https://kc.example.com:8443" }]);
  await page.getByRole("button", { name: "Settings" }).click();
  await expect(page.getByText("Someone asks you for tokens")).toBeVisible();
  await expect(page.getByText("Open at login")).toBeVisible();
});

test("first sign-in: Other server asks for the address, Back returns", async ({ page }, info) => {
  onlyDark(info.project.name);
  await signsIn(page);
  await open(page, fixtures(), OFFER);
  await page.getByRole("button", { name: "Other server" }).click();
  await expect(page.getByLabel("Server address")).toHaveValue("");
  await axeClean(page, "another server");
  await page.getByRole("button", { name: "Back" }).click();
  await expect(page.getByText("kc.example.com:8443", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Other server" }).click();
  await page.getByLabel("Server address").fill("other.example.com");
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByTestId("footer")).toBeVisible();
  expect(await shell(page, "check_server")).toEqual([{ address: "other.example.com" }]);
  expect(await shell(page, "sign_in")).toEqual([{ fresh: false }]);
});

test("first sign-in: a server that cannot be used says so and can be changed; a long host is shown whole", async ({ page }, info) => {
  onlyDark(info.project.name);
  const host = "keyconnect.platform-engineering-and-developer-experience.internal-tools.example.com";
  await page.addInitScript(() => { (globalThis as any).kcReplies = { sign_in: async () => { throw new Error("There is no KeyConnect server at this address."); } }; });
  await open(page, fixtures(), { ...OFFER, suggested: `https://${host}` });
  const shown = page.getByText(host, { exact: true });
  await expect(shown).toBeVisible();
  expect(await shown.evaluate((e) => { const c = e.closest(".card")!.getBoundingClientRect(), g = document.createRange(); g.selectNodeContents(e); const r = g.getBoundingClientRect(); return r.right <= c.right && getComputedStyle(e).textOverflow !== "ellipsis"; })).toBe(true);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveText("There is no KeyConnect server at this address.");
  await expect(page.getByRole("button", { name: "Other server" })).toBeVisible();
});

test("first sign-in: an Open in app link wins over the installer's name; Connect signs in without a second click", async ({ page }, info) => {
  onlyDark(info.project.name);
  await signsIn(page);
  await page.addInitScript(() => { (globalThis as any).kcReplies.answer_link = async () => ({ signin: "https://keyconnect.example.com" }); });
  await open(page, fixtures(), { ...OFFER, pending_link: { kind: "confirm", host: "keyconnect.example.com", text: "Connect to keyconnect.example.com?" } });
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByTestId("footer")).toBeVisible();
  expect(await shell(page, "sign_in")).toEqual([{ fresh: false }]);
});

// A sign-in task that broke in the shell (a panic, issue #3) rejects with SIGN_IN_BROKE: the wizard leaves
// "Finish in your browser" and shows the error with Sign in to retry.
test("Linux: a broken sign-in leaves Finish in your browser with an error", async ({ page }, info) => {
  onlyDark(info.project.name);
  const broke = "Sign-in did not finish because of an error in KeyConnect. Try again; if it keeps failing, restart the app.";
  await page.addInitScript((msg) => { (globalThis as any).kcReplies = { sign_in: async () => {
    await new Promise((r) => setTimeout(r, 300));
    throw new Error(msg);
  } }; }, broke);
  await open(page, fixtures(), { setup: true, server: null });
  await page.getByLabel("Server address").fill("keyconnect.example.com");
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Finish in your browser" })).toBeVisible();
  await expect(page.getByRole("alert")).toHaveText(broke);
  await expect(page.getByRole("heading", { name: "Finish in your browser" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Sign in" })).toBeEnabled();
});

// easy-first-sign-in D8: "Open in app" on Ben's website while the app is open for Nora.
const NORA = row("nora", "Nora Park", "kc.localhost", { active: true });
test("Open in app for another person with an account here: whose app this is, Switch to Ben", async ({ page }) => {
  await page.addInitScript(() => { (globalThis as any).kcReplies = { answer_link: async () => ({ ok: true }) }; });
  const ben = { ...BEN, active: false };
  await open(page, fixtures(), { ...signedIn, accounts: [NORA, ben], pending_link: { kind: "person", host: "kc.localhost", text: "You're signed in as Nora Park here", name: "Nora Park", accounts: [ben] } });
  await expect(page.getByRole("heading", { name: "You're signed in as Nora Park here" })).toBeVisible();
  await expect(page.getByText("The website is open for Ben Miller.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Stay as Nora" })).toBeVisible();
  await axeClean(page, "another person");
  await page.getByRole("button", { name: "Switch to Ben" }).click();
  expect(await shell(page, "answer_link")).toEqual([{ yes: true }]);
});

test("Open in app for a person without an account here: Add account signs in on the same server", async ({ page }, info) => {
  onlyDark(info.project.name);
  await page.addInitScript(() => { (globalThis as any).kcReplies = { answer_link: async () => ({ signin: "https://kc.localhost:8443" }), sign_in: () => new Promise(() => {}) }; });
  await open(page, fixtures(), { ...signedIn, accounts: [NORA], pending_link: { kind: "person", host: "kc.localhost", text: "You're signed in as Nora Park here", name: "Nora Park", accounts: [] } });
  await expect(page.getByText("The website is open for someone else.")).toBeVisible();
  await page.getByRole("button", { name: "Add account" }).click();
  expect(await shell(page, "sign_in")).toEqual([{ address: "https://kc.localhost:8443", fresh: true }]);
});

test("an address typed before the app was quit is still there; the Sign in step names the server", async ({ page }, info) => {
  onlyDark(info.project.name);
  await page.addInitScript(() => { (globalThis as any).kcReplies = { check_server: async () => { (globalThis as any).kcBridge.emit("kc://status", { setup: true, server: "https://kc.example.org:8443", host: "kc.example.org", typed: "https://kc.example.org:8443", signed_in: false, onboarded: false, notices: [], pending_link: null, accounts: [] }); return {}; } }; });
  await open(page, fixtures(), { ...OFFER, typed: "https://kc.example.org:8443" }); // wins over the installer's name
  await expect(page.getByLabel("Server address")).toHaveValue("https://kc.example.org:8443");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
  await expect(page.getByText("kc.example.org:8443", { exact: true })).toBeVisible();
});

test("Connect with an API key: the budget's example is a hint, and an error keeps everything typed", async ({ page }) => {
  const fx = fixtures(); fx.providers = catalog();
  await open(page, fx);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("button", { name: "Groq" }).click();
  const sheet = page.getByRole("dialog"); const budget = sheet.getByLabel("Weekly budget in dollars");
  expect(await budget.getAttribute("placeholder")).toBeNull();
  await expect(sheet.getByText("Whole dollars, for example 100.")).toBeVisible();
  await sheet.getByLabel("API Key").fill("gsk-typed");
  await sheet.getByLabel("Name (optional)").fill("Work Groq");
  await emit(page, "kc://refresh", null); // a reload meanwhile redraws the sheet
  await sheet.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(sheet.getByRole("alert")).toHaveText("Enter a weekly budget in whole dollars from $1 to $100,000");
  await expect(sheet.getByLabel("API Key")).toHaveValue("gsk-typed");
  await expect(sheet.getByLabel("Name (optional)")).toHaveValue("Work Groq");
  await axeClean(page, "connect with a key, error");
  await budget.fill("100");
  const post = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/api/app/accounts"));
  await sheet.getByRole("button", { name: "Connect", exact: true }).click();
  expect(JSON.parse((await post).postData() || "{}")).toMatchObject({ provider_id: "groq", label: "Work Groq", weekly_budget_usd: 100, fields: { api_key: "gsk-typed" } });
});

test("Enter in a server address continues like the button; an unusable one keeps the field", async ({ page }, info) => {
  onlyDark(info.project.name);
  await page.addInitScript(() => { (globalThis as any).kcReplies = { check_server: async (a: any) => { if (a.address === "nope") throw "Not a KeyConnect server"; return {}; } }; });
  await open(page, fixtures(), { ...OFFER, suggested: null });
  const field = page.getByLabel("Server address");
  await field.fill("nope");
  await field.press("Enter");
  await expect(page.getByRole("alert")).toHaveText("Not a KeyConnect server");
  await expect(field).toBeFocused();
  await field.fill("kc.example.org");
  await field.press("Enter");
  await expect(step(page)).toContainText("Sign in");
  const signIns = () => page.evaluate(() => (globalThis as any).kcCalls.filter((c: any) => c.cmd === "sign_in").map((c: any) => c.args.address));
  expect(await signIns()).toEqual([]); // the sign-in is its own click
});

test("Enter in Other server signs in there; nothing happens while the field is empty", async ({ page }, info) => {
  onlyDark(info.project.name);
  await open(page, fixtures(), { ...signedOut, onboarded: true, server: "https://kc.example.com", host: "kc.example.com", accounts: [] });
  await page.getByRole("button", { name: "Other server" }).click();
  const field = page.getByRole("textbox", { name: "Server" });
  const signIns = () => page.evaluate(() => (globalThis as any).kcCalls.filter((c: any) => c.cmd === "sign_in").map((c: any) => c.args.address));
  await field.fill("");
  await field.press("Enter");
  expect(await signIns()).toEqual([]);
  await field.fill("kc.example.org");
  await field.press("Enter");
  await expect.poll(signIns).toEqual(["kc.example.org"]);
});

for (const late of [false, true]) test(`the keychain opens while a sign-in waits in the browser: the remembered account is back without Cancel or a restart${late ? ", then Sign out" : ""}`, async ({ page }, info) => {
  onlyDark(info.project.name);
  await page.addInitScript(() => { (globalThis as any).kcReplies = { switch_account: async () => ({ signin: true }), sign_in: () => new Promise((_, no) => { (globalThis as any).kcEnd = () => no("Sign-in cancelled"); }) }; });
  const nora = { id: "a1", name: "Nora", host: "kc.example.com", active: false, ended: false };
  const locked = { ...signedOut, onboarded: true, server: "https://kc.example.com", host: "kc.example.com", accounts: [nora] };
  await open(page, fixtures(), locked);
  await page.getByRole("button", { name: /Nora/ }).click();
  await expect(page.getByRole("heading", { name: "Finish in your browser" })).toBeVisible();
  const back = { ...locked, setup: false, signed_in: true, footer: "connected", footer_text: "Connected · kc.example.com", accounts: [{ ...nora, active: true }] };
  await emit(page, "kc://status", back);
  await expect(page.getByText("Claude Max", { exact: true })).toBeVisible();
  const end = () => page.evaluate(() => (globalThis as any).kcEnd()); // the page in the browser is given up
  if (!late) await end();
  await expect(page.getByText("Claude Max", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Settings" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await emit(page, "kc://status", locked);
  await expect(page.getByRole("button", { name: /Nora/ })).toBeVisible();
  if (late) await end();
  await expect(page.getByRole("alert")).toHaveCount(0); // its error belongs to a sign-in nobody waits for
});
