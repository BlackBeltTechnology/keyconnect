// L3 exemplar: runs once per theme project (light, dark, contrast). Copy this shape:
// fixtures from fixtures.ts, assert on rendered UI only, and finish with expectAccessible.
import { expect, expectAccessible, test } from "./fixtures";
import { mockApi } from "./web-api";

const THEME: Record<string, string> = { light: "light", dark: "dark", contrast: "contrast" };

test("web client follows the system theme and passes axe", async ({ page }, info) => {
  await mockApi(page); // /api/web/* from the shared mock
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", THEME[info.project.name]);
  await expectAccessible(page);
});

test("signed-in fixture passes the Keycloak login page into a real web session", async ({ signedIn }) => {
  await expect(signedIn).toHaveURL(/\/metrics$/);
  await expect(signedIn.getByText(/ana/i).first()).toBeVisible();
  expect((await signedIn.request.get("/api/web/me")).status()).toBe(200);
});
