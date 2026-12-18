// L3 tests of the desktop app v4 (D22, tasks 9.3, 9.4, 9.5) against the fake /api/app/*: the group's spare tokens move
// like any queue item when the group allows it, every setting saves itself (no Save button, a quiet "Saved", a failed save
// restores the stored value with the reason), and the asks list puts the latest ask first.
import { test, expect, type Page } from "@playwright/test";
import { open, type Fx } from "./fake";

const person = (name: string) => ({ user_id: `u-${name.split(" ")[0].toLowerCase()}`, name });
const win = (used: number) => ({ window: "week", used_pct: used, reset_at: new Date(Date.now() + 3 * 3600e3).toISOString(), known: true });
const own = (id: string, label: string, o: Record<string, unknown> = {}) => ({
  id, label, provider: "claude", provider_name: "Claude", plan: "subscription_window", status: "active", paused_by: null, windows: [win(35)], left_pct: 65,
  sharing_enabled: false, limit_pct: 60, leftovers_enabled: false, limit_min_pct: 10, limit_max_pct: 80, weekly_budget_usd: null,
  plan_name: null, fee_usd: null, fee_by_owner: false, provider_email: null, gifts_given: [], ...o,
});
const gift = (id: string, label: string, giver: string) => ({
  gift_id: id, account_id: `x-${id}`, account_label: label, provider_name: "Claude", giver: person(giver), receiver: person("Ben Miller"),
  amount: "10", unit: "pct", window_label: "week", status: "active", left_pct: 80, used_pct: 20, reset_at: null, ends_at: null,
});
const askable = (id: string, label: string, owner: string, left: number, last: string | null) => ({
  account_id: id, label, provider_name: "Claude", owner: person(owner), unit: "pct", window_label: "week", max_amount: "50",
  can_ask: true, reason: null, left_pct: left, last_asked_at: last,
});

function fixtures(movable = true): Fx {
  return {
    me: { user_id: "u-ben", name: "Ben Miller", email: "ben@example.com", group: { id: "g1", name: "platform" }, group_state: "one",
      notifications: { asks: true, answers: true, login_expiry: true, gift_almost_gone: false, running_low: true } },
    accounts: [own("a1", "Own A")],
    gifts: { received: [gift("g1", "Ana's Claude", "Ana Silva")], given: [] },
    queue: { items: [{ kind: "own", account_id: "a1" }, { kind: "gift", gift_id: "g1" }, { kind: "spare" }], spare: [], low: null, spare_movable: movable },
    askable: [], asks: { incoming: [], outgoing: [] }, writes: [], bodies: [],
  };
}

const onlyDark = (name: string) => test.skip(name !== "dark", "theme-independent");
const titles = (page: Page) => page.getByRole("list", { name: "Your queue" }).locator(".title");
const bodyOf = (fx: Fx, write: string) => fx.bodies![fx.writes.lastIndexOf(write)];

test.describe("Your queue (desktop-client, 9.3)", () => {
  test("spare tokens moved first are saved at once and survive a restart", async ({ page }, info) => {
    onlyDark(info.project.name);
    const fx = fixtures(); await open(page, fx);
    await expect(titles(page)).toHaveText(["Own A", "Ana's Claude", "Group's spare tokens"]);
    await page.getByRole("button", { name: "Move Group's spare tokens up" }).click();
    await expect(titles(page)).toHaveText(["Own A", "Group's spare tokens", "Ana's Claude"]);
    await page.getByRole("button", { name: "Move Group's spare tokens up" }).click();
    await expect(titles(page)).toHaveText(["Group's spare tokens", "Own A", "Ana's Claude"]);
    await expect(page.getByRole("button", { name: "Move Group's spare tokens up" })).toBeDisabled();
    await expect(page.getByRole("button", { name: "Save" })).toHaveCount(0);
    expect(bodyOf(fx, "PUT /api/app/queue").items.map((i: any) => i.kind)).toEqual(["spare", "own", "gift"]);
    await page.reload(); // the app closed and opened again: the server's stored order
    await expect(titles(page)).toHaveText(["Group's spare tokens", "Own A", "Ana's Claude"]);
    await expect(page.getByRole("list", { name: "Your queue" }).locator(".n")).toHaveText(["1", "2", "3"]);
  });

  test("a group that does not allow it keeps the spare tokens last, with no move buttons", async ({ page }, info) => {
    onlyDark(info.project.name);
    const fx = fixtures(false);
    fx.queue.items = [{ kind: "spare" }, { kind: "own", account_id: "a1" }, { kind: "gift", gift_id: "g1" }]; // saved elsewhere
    await open(page, fx);
    await expect(titles(page)).toHaveText(["Own A", "Ana's Claude", "Group's spare tokens"]);
    await expect(page.getByRole("button", { name: /^Move Group's spare tokens/ })).toHaveCount(0);
    await page.getByRole("button", { name: "Move Ana's Claude up" }).click();
    expect(bodyOf(fx, "PUT /api/app/queue").items.map((i: any) => i.kind)).toEqual(["gift", "own", "spare"]);
  });

  test("a refused move shows the server's order again with a note", async ({ page }, info) => {
    onlyDark(info.project.name);
    const fx = fixtures(); await open(page, fx);
    fx.fail = { "PUT /api/app/queue": 400 };
    fx.queue.items = [{ kind: "gift", gift_id: "g1" }, { kind: "own", account_id: "a1" }, { kind: "spare" }]; // changed on another device
    await page.getByRole("button", { name: "Move Own A down" }).click();
    await expect(page.getByText("Your queue changed elsewhere. This is the current order.")).toBeVisible();
    await expect(titles(page)).toHaveText(["Ana's Claude", "Own A", "Group's spare tokens"]);
  });
});

test.describe("Settings save as you change them (desktop-client, 9.4)", () => {
  const expand = async (page: Page, name = "Own A") => page.getByRole("button", { name: new RegExp(`^${name}`) }).first().click();

  test("sharing controls save on their own with a quiet Saved and no Save button", async ({ page }, info) => {
    onlyDark(info.project.name);
    const fx = fixtures(); await open(page, fx);
    await expand(page);
    await expect(page.getByRole("button", { name: "Save", exact: true })).toHaveCount(0);
    await page.getByRole("checkbox", { name: "Let my group use it" }).check();
    await expect(page.getByTestId("saved-open-a1")).toHaveText("Saved");
    expect(bodyOf(fx, "PUT /api/app/accounts/a1/sharing")).toEqual({ sharing_enabled: true });
    await expect(page.locator(".toast")).toHaveCount(0);
    const slider = page.getByRole("slider", { name: "Don't let others go over" });
    await slider.fill("70");
    await expect(page.getByTestId("saved-limit-a1")).toHaveText("Saved");
    expect(bodyOf(fx, "PUT /api/app/accounts/a1/sharing")).toEqual({ limit_pct: 70 });
    await page.getByRole("checkbox", { name: /Give away what I won't use/ }).check();
    expect(bodyOf(fx, "PUT /api/app/accounts/a1/sharing")).toEqual({ leftovers_enabled: true });
    await expect(page.getByTestId("saved-spare-a1")).toHaveText("Saved");
    await expect(page.getByTestId("saved-spare-a1")).toHaveCount(0, { timeout: 4000 }); // gone after 2 s
  });

  test("a failed save restores the stored value and says why next to it", async ({ page }, info) => {
    onlyDark(info.project.name);
    const fx = fixtures(); fx.accounts = [own("a1", "Own A", { sharing_enabled: true })];
    await open(page, fx);
    await page.route("**/api/app/accounts/a1/sharing", (r) => r.abort("internetdisconnected"));
    await expand(page);
    const slider = page.getByRole("slider", { name: "Don't let others go over" });
    await slider.fill("80");
    await expect(page.getByText("Couldn't save. Check your connection.")).toBeVisible();
    await expect(slider).toHaveValue("60");
    await expect(page.locator(".toast")).toHaveCount(0);
  });

  test("closing the popover right after a change keeps it", async ({ page }, info) => {
    onlyDark(info.project.name);
    const fx = fixtures(); fx.accounts = [own("a1", "Own A", { sharing_enabled: true })];
    await open(page, fx);
    await expand(page);
    await page.getByRole("checkbox", { name: /Give away what I won't use/ }).check();
    // the popover closes and opens again
    await page.evaluate(() => { Object.defineProperty(document, "hidden", { configurable: true, get: () => true }); document.dispatchEvent(new Event("visibilitychange")); });
    await page.evaluate(() => { Object.defineProperty(document, "hidden", { configurable: true, get: () => false }); document.dispatchEvent(new Event("visibilitychange")); });
    await expand(page);
    await expect(page.getByRole("checkbox", { name: /Give away what I won't use/ })).toBeChecked();
  });

  test("rename saves on Enter and on leaving the box, with no Save button", async ({ page }, info) => {
    onlyDark(info.project.name);
    const fx = fixtures(); fx.accounts = [own("a1", "Work"), own("a2", "Other")];
    fx.queue.items = [{ kind: "own", account_id: "a1" }, { kind: "own", account_id: "a2" }, { kind: "spare" }];
    await open(page, fx);
    await page.getByRole("button", { name: "Rename Work" }).click();
    await expect(page.getByRole("button", { name: /^Save/ })).toHaveCount(0);
    const box = page.getByRole("textbox", { name: "Account name" });
    await box.fill(" Home ");
    await box.press("Enter");
    expect(bodyOf(fx, "PATCH /api/app/accounts/a1")).toEqual({ label: "Home" });
    fx.accounts[0].label = "Home";
    await expect(page.getByTestId("saved-name-a1")).toHaveText("Saved");
    await expect(page.locator(".toast")).toHaveCount(0);
    await page.getByRole("button", { name: "Rename Other" }).click();
    await page.getByRole("textbox", { name: "Account name" }).fill("Desk");
    await page.getByRole("heading", { name: "Your accounts" }).click(); // elsewhere in the popover
    await expect.poll(() => bodyOf(fx, "PATCH /api/app/accounts/a2")).toEqual({ label: "Desk" });
  });

  test("plan fee saves when leaving the field or on Enter", async ({ page }, info) => {
    onlyDark(info.project.name);
    const fx = fixtures(); fx.accounts = [own("a1", "Own A", { plan_name: "Max", fee_usd: "100.00" })];
    await open(page, fx);
    await expand(page);
    const fee = page.getByRole("textbox", { name: "Plan fee per month (optional)" });
    await fee.fill("80");
    await fee.blur();
    await expect(page.getByTestId("saved-fee-a1")).toHaveText("Saved");
    expect(bodyOf(fx, "PATCH /api/app/accounts/a1")).toEqual({ fee_usd: 80 });
    await fee.fill("");
    await fee.press("Enter");
    await expect.poll(() => bodyOf(fx, "PATCH /api/app/accounts/a1")).toEqual({ fee_usd: null });
  });

  test("device name shows the computer name as text and saves 1 s after typing", async ({ page }, info) => {
    onlyDark(info.project.name);
    await open(page, fixtures(), { os_name: "Botond's MacBook Pro", device_label: "" });
    await page.getByRole("button", { name: "Settings" }).click();
    const field = page.getByRole("textbox", { name: "Device name" });
    await expect(field).toHaveValue("Botond's MacBook Pro");
    expect(await field.getAttribute("placeholder")).toBeFalsy();
    await field.fill("desk");
    await expect(page.getByTestId("saved-device")).toHaveText("Saved", { timeout: 3000 });
    const calls = await page.evaluate(() => (globalThis as any).kcCalls.filter((c: any) => c.cmd === "set_device_label"));
    expect(calls.map((c: any) => c.args.label)).toEqual(["desk"]);
    await expect(page.locator(".toast")).toHaveCount(0);
  });
});

test("Last asked first (desktop-client, 9.5): the list and the picker", async ({ page }, info) => {
  onlyDark(info.project.name);
  const fx = fixtures();
  const ago = (h: number) => new Date(Date.now() - h * 3600e3).toISOString();
  fx.askable = [
    askable("p1", "Rob Claude Private", "Robert Kiss", 80, null),
    askable("an", "Anthropic", "Gabor Nagy", 30, ago(24)),
    askable("c1", "Rob Claude Ceges", "Robert Kiss", 20, ago(1)),
    askable("lo", "Small", "Kenji Watanabe", 10, null),
  ];
  await open(page, fx);
  await page.getByRole("tab", { name: /Asks/ }).click();
  const order = ["Rob Claude Ceges", "Anthropic", "Rob Claude Private", "Small"];
  await expect(page.locator(".section").first().locator(".card .title")).toHaveText(order.slice(0, 3)); // top 3, then "See all"
  await page.getByRole("button", { name: "Ask for tokens" }).click();
  await expect(page.getByRole("dialog").locator("[data-pick] .title")).toHaveText(order);
});
