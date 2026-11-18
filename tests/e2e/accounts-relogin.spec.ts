// WP-accounts L3 (task 6.41, F205): Priya's "Ask someone in <group>" row for Kenji's account follows the server
// events while Kenji's login is revoked and after he signs in again, without a reload. The server half (Priya gets
// `account.changed` for both status changes) is the accounts unit test test_6_41_group_members_hear_needs_login_and_its_end.
import { expect, test } from "@playwright/test";
import { emit, fixtures, onlyDark, openDesktop, own, person } from "./sharing-desktop";

const kenji = (o: Record<string, unknown> = {}) => ({ account_id: "k1", label: "Kenji Claude", owner: person("Kenji Watanabe"), unit: "pct",
  window_label: "week", max_amount: "50", can_ask: true, reason: null, ...o });
// what GET /api/app/group/accounts answers today for a needs_login account (sharing/asks.why_not_askable)
const NEEDS_LOGIN = { can_ask: false, reason: "Needs sign-in" };
const changed = (id: number, status: string) => ({ id, type: "account.changed", data: { account_id: "k1", status } });

async function priya(page: import("@playwright/test").Page) {
  const fx = fixtures();
  fx.me = { ...fx.me, user_id: "u-priya", name: "Priya Raman", email: "priya@example.com" };
  fx.accounts = [own("p1", "Priya Gemini", { provider: "google" })]; // the group list shows next to own accounts
  fx.askable = [kenji()];
  await openDesktop(page, fx);
  return { fx, row: page.locator(".card", { hasText: "Kenji Watanabe" }) };
}

test("6.41 F205 Ask Kenji is disabled while his login is revoked and enabled after he signs in again, no reload", async ({ page }, info) => {
  onlyDark(info);
  const { fx, row } = await priya(page);
  const ask = row.getByRole("button", { name: "Ask Kenji" });
  await expect(ask).toBeEnabled();
  await page.evaluate(() => { (globalThis as any).kcNoReload = true; });

  fx.askable = [kenji(NEEDS_LOGIN)];
  await emit(page, "kc://event", changed(51, "needs_login"));
  await expect(ask).toBeDisabled();

  fx.askable = [kenji()];
  await emit(page, "kc://event", changed(52, "active"));
  await expect(ask).toBeEnabled();
  expect(await page.evaluate(() => (globalThis as any).kcNoReload)).toBe(true); // same document: no reload
});

test("6.41 F205 the row says \"Kenji needs to sign in again\"", async ({ page }, info) => {
  onlyDark(info);
  // Spec text (subscription-accounts, desktop-client "Owner needs sign-in"); today the row shows
  // "Kenji Watanabe · Needs sign-in" (reason string from WP-sharing, rendering WP-desktop). Flips when fixed.
  test.fail(true, "row text is the server reason \"Needs sign-in\", not \"Kenji needs to sign in again\"");
  const { fx, row } = await priya(page);
  fx.askable = [kenji(NEEDS_LOGIN)];
  await emit(page, "kc://event", changed(51, "needs_login"));
  await expect(row.getByRole("button", { name: "Ask Kenji" })).toBeDisabled();
  await expect(row).toContainText("Kenji needs to sign in again", { timeout: 3000 });
});
