// The screenshots of the user docs (docs/assets/screens), from the built pages with the tests' sample data.
// Refresh them: KC_DOCS_SCREENS=1 npx --prefix tests/e2e playwright test -c tests/e2e/plugin-built.config.ts docs-screens --project desktop-dark
import { expect, test, type Page } from "@playwright/test";
import { settled } from "./admin-invariants";
import { fakePlugin, openPlugin, story } from "./plugin-fake";

test.skip(!process.env.KC_DOCS_SCREENS, "only on request");
test.skip(({ viewport }) => viewport?.width !== 1440, "one size");
test.use({ viewport: { width: 1440, height: 900 }, colorScheme: "light" });

const DIR = new URL("../../docs/assets/screens/", import.meta.url).pathname;
const shot = async (page: Page, name: string) => { await settled(page); await page.mouse.move(0, 0); await page.screenshot({ path: `${DIR}${name}.png` }); };

/** The sample data without its attack strings. */
const sample = () => JSON.parse(JSON.stringify(story()).replaceAll(/<img[^>]*>/g, "Claude Pro")) as ReturnType<typeof story>;

const PAGES: [string, string, ((page: Page) => Promise<unknown>)?][] = [
  ["plugin-groups", "groups"], ["plugin-models", "models", (p) => p.getByRole("button", { name: "Expand all" }).click()], ["plugin-people", "people"],
  ["plugin-person", "people", (p) => p.locator('[data-action="personOpen"]').first().click()],
  ["plugin-pool", "pool"], ["plugin-pool-details", "pool", async (p) => { await p.getByRole("button", { name: "Expand all" }).click(); await p.locator("[data-row-main]").first().click(); }],
  ["plugin-health", "health"], ["plugin-audit", "audit"],
];
for (const [name, tab, then] of PAGES) test(`docs ${name}`, async ({ page }) => {
  await fakePlugin(page, sample());
  await openPlugin(page, tab);
  await expect(page.locator("main h1, h1").first()).toBeVisible();
  await expect(page.locator('[data-island^="table:"]:not(:has(> .island))')).toHaveCount(0);
  await then?.(page);
  await shot(page, name);
});
test("docs plugin-keys and plugin-requests: the lower parts of People and Health", async ({ page }) => {
  await fakePlugin(page, sample());
  await openPlugin(page, "people");
  await page.getByRole("region", { name: "Keys", exact: true }).scrollIntoViewIfNeeded();
  await shot(page, "plugin-keys");
  await openPlugin(page, "health");
  await page.locator("main .panel, main [data-slot=card]").last().scrollIntoViewIfNeeded();
  await shot(page, "plugin-requests");
});
