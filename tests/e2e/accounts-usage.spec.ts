// WP-accounts L3 (task 7.57, F208): Ben's own-account row on the desktop bundled view follows his usage snapshot
// crossing the 2 h freshness bound ("Usage unknown, shared use paused") and a fresh snapshot arriving (new % left),
// view open throughout. The server half (`quota.usage_flips`: one `account.changed` with `usage_known` per
// transition, to the owner and the group) is L1 `test_accounts_quota.py`.
import { expect, test } from "@playwright/test";
import { emit, fixtures, onlyDark, openDesktop, own } from "./sharing-desktop";

const UNKNOWN = "Usage unknown, shared use paused";
const win = (used: number, known: boolean) => [{ window: "5h", used_pct: used, reset_at: new Date(Date.now() + 3600e3).toISOString(), known }];
const flip = (id: number, known: boolean) => ({ id, type: "account.changed", data: { account_id: "a1", status: "active", usage_known: known } });

test("7.57 F208 the row converges to usage unknown, then clears to the new tokens left", async ({ page }, info) => {
  onlyDark(info);
  const fx = fixtures();
  fx.accounts = [own("a1", "Ben Claude", { windows: win(40, true), left_pct: 60 })];
  await openDesktop(page, fx);
  const card = page.locator(".card", { hasText: "Ben Claude" }).first();
  const left = card.locator(".free b").first();
  await expect(left).toHaveText("60%");
  await expect(card).not.toContainText(UNKNOWN);

  fx.accounts = [own("a1", "Ben Claude", { windows: win(40, false), left_pct: 60 })]; // snapshot now 2 h old
  await emit(page, "kc://event", flip(71, false));
  await expect(card).toContainText(UNKNOWN);

  fx.accounts = [own("a1", "Ben Claude", { windows: win(45, true), left_pct: 55 })]; // fresh snapshot
  await emit(page, "kc://event", flip(72, true));
  await expect(card).not.toContainText(UNKNOWN);
  await expect(left).toHaveText("55%");
  await expect(card).toContainText("Group can use it up to 60%");
});
