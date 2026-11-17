// L3 exemplar: runs once per theme project (light, dark, contrast). Copy this shape:
// fixtures from fixtures.ts, assert on rendered UI only, and finish with expectAccessible.
import { expect, expectAccessible, test } from "./fixtures";

const THEME: Record<string, string> = { light: "light", dark: "dark", contrast: "contrast" };

test("web client follows the system theme and passes axe", async ({ page }, info) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "KeyConnect" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", THEME[info.project.name]);
  await expectAccessible(page);
});

test("signed-in fixture passes the Keycloak login page", async ({ signedIn }) => {
  await expect(signedIn).toHaveURL(/\/auth\/realms\/kc-e2e\/account/);
  await expect(signedIn.getByText(/ana/i).first()).toBeVisible();
});
