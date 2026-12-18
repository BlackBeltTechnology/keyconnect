// L3 on mockups/desktop-relogin (task 9.11, desktop-client "Sign in again from the account row"): the button is on the
// closed row, every state renders in light and dark, Disconnect only in the opened row.
import { expect, test, type Locator, type Page } from "@playwright/test";

const open = (page: Page, state: string, theme: string) => page.goto(`index.html#state=${state}&theme=${theme}`);
const col = (page: Page, state: string) => page.locator(`.col[data-state="${state}"]`);
// rendered lines of a text element (height / line-height)
const lines = (l: Locator) => l.evaluate((el) => Math.round(el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight)));

// Not crowded: name 1 line, meta at most 2, badge and button on one line with the normal gap, left aligned with the text.
async function roomy(card: Locator) {
  expect(await lines(card.getByTestId("name"))).toBe(1);
  expect(await lines(card.getByTestId("meta"))).toBeLessThanOrEqual(2);
  const line = card.getByTestId("relogin-line");
  const badge = await line.locator(".badge").boundingBox(); const btn = await line.getByRole("button", { name: "Sign in again" }).boundingBox();
  const name = await card.getByTestId("name").boundingBox();
  expect(badge && btn && name).toBeTruthy();
  expect(Math.abs((badge!.y + badge!.height / 2) - (btn!.y + btn!.height / 2))).toBeLessThan(2); // one line
  const gap = await line.evaluate((el) => parseFloat(getComputedStyle(el).columnGap));
  expect(Math.round(btn!.x - (badge!.x + badge!.width))).toBe(Math.round(gap));
  expect(Math.abs(badge!.x - name!.x)).toBeLessThan(2); // aligned with the name
  // last known usage stays: % left, the window bars with their reset lines, dimmed, and when it was seen
  await expect(card.getByTestId("left")).toContainText("42%");
  await expect(card.getByTestId("bars").locator(".bar")).toHaveCount(2);
  await expect(card.getByTestId("bars").getByText(/New tokens in/)).toHaveCount(2);
  await expect(card.getByTestId("last-known")).toHaveText("Last known 2 h ago");
  expect(Number(await card.getByTestId("bars").locator(".bar").first().evaluate((el) => getComputedStyle(el).opacity))).toBeLessThan(1);
}

for (const theme of ["light", "dark"]) {
  test.describe(theme, () => {
    test("A: Sign in again on the closed row, Disconnect hidden", async ({ page }) => {
      await open(page, "a", theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      const card = col(page, "a").getByTestId("claude-card");
      await expect(card.getByTestId("claude-toggle")).toHaveAttribute("aria-expanded", "false");
      await expect(card.getByRole("button", { name: "Sign in again" })).toBeVisible();
      await expect(card.getByText("Signed out")).toBeVisible();
      await expect(card.getByTestId("disconnect")).toHaveCount(0);
      await roomy(card);
      await expect(col(page, "b")).toBeHidden();
    });

    test("B: browser sheet titled for the account", async ({ page }) => {
      await open(page, "b", theme);
      const sheet = col(page, "b").getByRole("dialog");
      await expect(sheet.getByRole("heading", { name: "Sign in again to Claude Max" })).toBeVisible();
      await expect(sheet.getByRole("button", { name: "Open browser" })).toBeVisible();
      await expect(sheet.getByRole("button", { name: "Copy sign-in link" })).toBeVisible();
    });

    test("B2: device code sheet", async ({ page }) => {
      await open(page, "b2", theme);
      const sheet = col(page, "b2").getByRole("dialog");
      await expect(sheet.getByRole("heading", { name: "Sign in again to Copilot" })).toBeVisible();
      await expect(sheet.getByLabel("Device code")).toBeVisible();
      await expect(sheet.getByRole("button", { name: "Copy and open" })).toBeVisible();
    });

    test("C: success note, row back to normal", async ({ page }) => {
      await open(page, "c", theme);
      await expect(col(page, "c").getByTestId("toast")).toHaveText("Signed in again. Sharing and gifts are unchanged.");
      const card = col(page, "c").getByTestId("claude-card");
      await expect(card.getByText("Group 60% · Ana 10%")).toBeVisible();
      await expect(card.getByRole("button", { name: "Sign in again" })).toHaveCount(0);
    });

    test("D: different account keeps the old login", async ({ page }) => {
      await open(page, "d", theme);
      const sheet = col(page, "d").getByRole("dialog");
      await expect(sheet.getByRole("heading", { name: "Not signed in" })).toBeVisible();
      await expect(sheet.getByRole("alert")).toHaveText("This is a different account; connect it as a new account");
      await expect(sheet.getByRole("button", { name: "Try again" })).toBeVisible();
      await roomy(col(page, "d").getByTestId("claude-card"));
    });

    test("E: opened row shows Disconnect", async ({ page }) => {
      await open(page, "e", theme);
      const card = col(page, "e").getByTestId("claude-card");
      await expect(card.getByTestId("claude-toggle")).toHaveAttribute("aria-expanded", "true");
      await expect(card.getByTestId("disconnect")).toBeVisible();
      await expect(card.getByRole("button", { name: "Sign in again" })).toBeVisible();
      await roomy(card);
    });
  });
}

test("all states side by side; the row button opens the browser sheet", async ({ page }) => {
  await open(page, "all", "dark");
  for (const s of ["a", "b", "b2", "c", "d", "e"]) await expect(col(page, s)).toBeVisible();
  await col(page, "a").getByRole("button", { name: "Sign in again" }).click();
  await expect(col(page, "b")).toBeVisible();
  await expect(col(page, "a")).toBeHidden();
});
