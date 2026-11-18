// WP-sharing L3: owner sharing settings in the desktop view (tasks 8.32, 8.34).
import { expect, test } from "@playwright/test";
import { fixtures, giftTo, onlyDark, openDesktop, own } from "./sharing-desktop";

test("8.32 F201 live sentence under the limit follows the slider and leftovers, never promises a reserve", async ({ page }, info) => {
  onlyDark(info);
  // Fails until WP-desktop's `say()` in client/ui/js/app.js uses the spec copy (share-requests "Live sentence under the
  // limit"); today it reads "The other N% stay yours unless ..." and ignores the leftovers switch.
  test.fail();
  const fx = fixtures(); fx.accounts = [own("a1", "Claude Max")];
  await openDesktop(page, fx);
  await page.getByRole("button", { name: /Claude Max/ }).click();
  const say = page.locator('[data-out="say-a1"]');
  const base = "Others can use your tokens until 10% are used. You are never stopped.";
  const spare = `${base} Near the reset, others may also use what you likely won't.`;
  await page.getByRole("slider", { name: "Don't let others go over" }).fill("10");
  await expect(say).toHaveText(base, { timeout: 2000 });
  await page.locator('[data-bind="spare"]').check();
  await expect(say).toHaveText(spare, { timeout: 2000 });
  await page.locator('[data-bind="spare"]').uncheck();
  await expect(say).toHaveText(base, { timeout: 2000 });
  expect(await page.locator(".window").innerText()).not.toMatch(/reserved/i);
});

test("8.34 F203 limit cannot drop below active gifts (15% + 20%)", async ({ page }, info) => {
  onlyDark(info);
  const fx = fixtures();
  fx.accounts = [own("a1", "Claude Max", { limit_pct: 40, limit_min_pct: 35, gifts_given: [giftTo("Ana Silva", "15"), giftTo("Tomás Herrera", "20")] })];
  await openDesktop(page, fx);
  await page.getByRole("button", { name: /Claude Max/ }).click();
  const slider = page.getByRole("slider", { name: "Don't let others go over" });
  await expect(slider).toHaveValue("40");
  await slider.focus();
  for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowLeft");
  await expect(slider).toHaveValue("35");
  await expect(slider).toHaveAttribute("min", "35"); // range input: aria-valuemin comes from min
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Saved. Others stop at 35% of Claude Max.")).toBeVisible();
  expect(fx.writes).toEqual([{ method: "PUT", path: "/api/app/accounts/a1/sharing", body: { sharing_enabled: true, limit_pct: 35, leftovers_enabled: false } }]);
});
