// WP-sync L3 (task 5.62, F107): the desktop bundled view's own-account card follows an admin disable and re-enable
// in LiteLLM (`kc_status: paused`, reconcile, then `active`, reconcile) through `account.changed`, no reload. The
// server half (reconcile marks the row `paused_by=admin` and clears it) is the L2 test_accounts_inactive.py.
import { expect, test } from "@playwright/test";
import { emit, fixtures, onlyDark, openDesktop, own } from "./sharing-desktop";

const changed = (id: number, status: string) => ({ id, type: "account.changed", data: { account_id: "a1", status } });

test("5.62 F107 the card converges to Paused by an admin, then back to active and stays there", async ({ page }, info) => {
  onlyDark(info);
  const fx = fixtures();
  fx.accounts = [own("a1", "Ana Claude")];
  await openDesktop(page, fx);
  const card = page.locator(".card", { hasText: "Ana Claude" }).first();
  await expect(card).toBeVisible();
  await expect(card).not.toContainText("Paused by an admin");

  fx.accounts = [own("a1", "Ana Claude", { status: "paused", paused_by: "admin" })];
  await emit(page, "kc://event", changed(61, "paused"));
  await expect(card).toContainText("Paused by an admin");

  fx.accounts = [own("a1", "Ana Claude")];
  await emit(page, "kc://event", changed(62, "active"));
  await expect(card).not.toContainText("Paused by an admin");
  for (let i = 0; i < 10; i++) { // never shows it again after the second reconcile
    await page.waitForTimeout(200);
    await expect(card).not.toContainText("Paused by an admin", { timeout: 1 });
  }
});
