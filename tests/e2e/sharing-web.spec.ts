// WP-sharing L3: sharing actions are desktop-only in the web client (task 8.36). /api/web/* from the shared mock.
import { expect, test } from "./fixtures";
import { mockApi } from "./web-api";

test("8.36 F206 open asks: count 2 then 1 after one expires, answer in the desktop app, no answer buttons", async ({ page }) => {
  const mock = await mockApi(page);
  mock.state.me.open_asks = 2; // Ben has 2 open incoming asks
  for (const [n, title] of [[2, "2 open asks"], [1, "1 open ask"]] as const) {
    if (n === 1) { mock.state.me.open_asks = 1; await page.reload(); } else await page.goto("/download");
    await expect(page.locator("main h1")).toHaveText("Desktop app");
    await expect(page.locator(".nav-link .count")).toHaveText(new RegExp(`^${n}\\b`));
    await expect(page.locator("main").getByText(title, { exact: true })).toBeVisible();
    await expect(page.getByText("Answer in the desktop app.")).toBeVisible();
    for (const name of ["Yes", "No thanks"]) await expect(page.getByRole("button", { name, exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^Yes, give/ })).toHaveCount(0);
  }
});
