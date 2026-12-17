// WP-sharing L3: ask cards and the asker's view in the desktop app (tasks 8.33, 8.35, 8.39).
import { expect, test } from "@playwright/test";
import { ask, emit, fixtures, onlyDark, openDesktop, own, person } from "./sharing-desktop";

const NO_ROOM = "Not enough room left to give";

test("8.33 F202 room left to give 4% disables Yes, 5% gives 5%", async ({ page }, info) => {
  onlyDark(info);
  const fx = fixtures(); fx.accounts = [own("a1", "Claude Max")];
  fx.asks.incoming = [ask("r4", "Ana Silva", { max_give: "4", room_ok: false }), ask("r5", "Kenji Watanabe", { max_give: "5", room_ok: true })];
  await openDesktop(page, fx);
  await page.getByRole("tab", { name: /Asks/ }).click();
  const card4 = page.locator(".u-askcard", { hasText: "Ana asks" }); const card5 = page.locator(".u-askcard", { hasText: "Kenji asks" });
  await expect(card4.getByRole("button", { name: NO_ROOM })).toBeDisabled();
  await expect(card4.getByRole("button", { name: /^Yes/ })).toHaveCount(0);
  await expect(card5.getByRole("button", { name: "Yes, give 5%" })).toBeEnabled();
  await expect(card5.getByRole("button", { name: NO_ROOM })).toHaveCount(0);
});

test("8.39 F211 dollar asks: room $47.50 caps the slider at $45 per week, $4.00 disables Yes", async ({ page }, info) => {
  onlyDark(info);
  const fx = fixtures(); fx.accounts = [own("a1", "Claude Max", { plan: "api_key", weekly_budget_usd: 100 })];
  const usd = { unit: "usd", amount: "50", window_label: "week" };
  fx.asks.incoming = [ask("d1", "Ana Silva", { ...usd, max_give: "47.50", room_ok: true }), ask("d2", "Kenji Watanabe", { ...usd, max_give: "4.00", room_ok: false })];
  await openDesktop(page, fx);
  await page.getByRole("tab", { name: /Asks/ }).click();
  const big = page.locator(".u-askcard", { hasText: "Ana asks" }); const small = page.locator(".u-askcard", { hasText: "Kenji asks" });
  await expect(big.getByText("Ana asks: can I get $50 of your Claude Max every week?")).toBeVisible();
  const slider = big.getByRole("slider", { name: "Give Ana" });
  await expect(slider).toHaveAttribute("max", "45");
  await slider.fill("45");
  await expect(big.getByRole("button", { name: "Yes, give $45" })).toBeEnabled();
  await expect(big.getByText("Fresh every week.", { exact: false })).toHaveCount(0); // ask-in-app text cut
  await expect(small.getByRole("button", { name: NO_ROOM })).toBeDisabled();
  await expect(small.getByRole("slider")).toHaveCount(0);
});

test("8.35 F204 yes answered during an SSE drop converges after the Last-Event-ID replay", async ({ page }, info) => {
  onlyDark(info);
  const fx = fixtures();
  const kenji = { account_id: "k1", label: "Kenji Claude", owner: person("Kenji Watanabe"), unit: "pct", window_label: "week", max_amount: "50", can_ask: true, reason: null };
  const out = { ...ask("o1", "Ben Miller", { amount: "25" }), account_id: "k1", account_label: "Kenji Claude", owner: person("Kenji Watanabe") };
  const priya = { gift_id: "gp", account_id: "p1", account_label: "Priya Gemini", giver: person("Priya Raman"), receiver: person("Ben Miller"), amount: "10", unit: "pct",
    window_label: "week", status: "active", left_pct: 8, used_pct: 2, reset_at: null, ends_at: null };
  fx.accounts = [own("a1", "GLM Coding Plan", { sharing_enabled: false })];
  fx.askable = [kenji]; fx.asks.outgoing = [out]; fx.gifts.received = [priya];
  fx.queue = { items: [{ kind: "own", account_id: "a1" }, { kind: "gift", gift_id: "gp" }, { kind: "spare" }] };
  await openDesktop(page, fx);
  await page.getByRole("tab", { name: /Asks/ }).click(); // the ask list lives on the Asks tab (ask-in-app)
  const kenjiRow = page.locator(".section").first().locator(".card", { hasText: "Kenji Claude" });
  await expect(kenjiRow.getByText("Asked for 25%")).toBeVisible();

  // The core loses the stream; Kenji says yes meanwhile (server: gift joins the end of Ben's queue).
  await emit(page, "kc://status", { setup: false, server: "https://keyconnect.example.com", host: "keyconnect.example.com", footer: "reconnecting",
    footer_text: "Reconnecting… · keyconnect.example.com", notices: [] });
  out.status = "yes";
  fx.gifts.received = [priya, { ...priya, gift_id: "gk", account_id: "k1", account_label: "Kenji Claude", giver: person("Kenji Watanabe"), amount: "25", left_pct: 25, used_pct: 0 }];
  fx.queue = { items: [{ kind: "own", account_id: "a1" }, { kind: "gift", gift_id: "gp" }, { kind: "gift", gift_id: "gk", new: true }, { kind: "spare" }] };
  // Resume with Last-Event-ID: the replay hands the event over, and a late live copy repeats it.
  await emit(page, "kc://status", { setup: false, server: "https://keyconnect.example.com", host: "keyconnect.example.com", footer: "connected",
    footer_text: "Connected · keyconnect.example.com", notices: [] });
  const answered = { id: 41, type: "ask.answered", data: { ask_id: "o1", answer: "yes", gift_id: "gk", account_id: "k1", account_label: "Kenji Claude",
    owner: person("Kenji Watanabe"), amount: "25", unit: "pct", window_label: "week", queue_position: 3 } };
  await emit(page, "kc://event", answered);
  await emit(page, "kc://event", answered);

  await expect(kenjiRow.getByText("Asked for 25%")).toHaveCount(0);
  await page.getByRole("tab", { name: "Accounts" }).click();
  const queue = page.locator('ol[aria-label="Your queue"] > li');
  await expect(queue).toHaveCount(4);
  await expect(queue.filter({ hasText: "Kenji Claude" })).toHaveCount(1);
  await expect(queue.nth(2)).toContainText("Kenji Claude");
  await expect(queue.nth(2)).toContainText("Gift from Kenji"); // short queue subtitle (desktop-client "Your queue")
  await page.getByRole("tab", { name: /Asks/ }).click();
  const asked = page.locator(".section", { has: page.getByRole("heading", { name: "You asked" }) }).locator(".card");
  await expect(asked).toHaveCount(1);
  await expect(asked).toContainText("You asked Kenji for 25% every week");
  await expect(asked).toContainText("Said yes");
});
