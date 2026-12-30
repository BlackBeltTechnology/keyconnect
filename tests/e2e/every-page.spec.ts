// Every page of the web client and of the LiteLLM plugin, at 390, 768 and 1440 px, light and dark, with each data set of
// data-sets.ts: no JavaScript error, no undefined / null / NaN / [object in a text, nothing wider than the screen, axe
// WCAG 2.2 AA clean. Catches a page that breaks on data nobody tried (an account without an owner).
import { expect, test, type Page } from "@playwright/test";
import { invariants, settled } from "./admin-invariants";
import { DATA } from "./data-sets";
import { fakePlugin, openPlugin } from "./plugin-fake";
import { mockApi } from "./web-api";

const WEB = ["/metrics", "/metrics/performance", "/metrics/accounts", "/metrics/people", "/api-access", "/download", "/device", "/group/members", "/group/accounts", "/group/sharing", "/group/audit"];
const PLUGIN = ["groups", "people", "pool", "models", "health", "audit"];

/** Collects what breaks on the page; `check` looks at what it shows now. */
function watch(page: Page) {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  return async (where: string) => {
    await settled(page);
    const bad = await page.evaluate(() => {
      const rx = /\b(undefined|null|NaN)\b|\[object/, out: string[] = [];
      for (const line of document.body.innerText.split("\n")) if (rx.test(line)) out.push(`text "${line.trim().slice(0, 80)}"`);
      for (const e of document.querySelectorAll("body *")) for (const a of ["aria-label", "title", "placeholder", "alt", "href"]) if (rx.test(e.getAttribute(a) ?? "")) out.push(`${a}="${e.getAttribute(a)}"`);
      const main = document.querySelector("main")!; // the plugin scrolls its page inside #main
      if (main.scrollWidth > main.clientWidth + 1) out.push(`the page is ${main.scrollWidth - main.clientWidth}px too wide`);
      for (const c of document.querySelectorAll<HTMLElement>("td")) if (c.clientWidth && c.nextElementSibling && c.scrollWidth > c.clientWidth + 1) out.push(`"${c.innerText.slice(0, 40)}" runs ${c.scrollWidth - c.clientWidth}px over the next column`);
      const width = document.documentElement.clientWidth;
      for (const e of document.querySelectorAll<HTMLElement>("body *")) {
        const r = e.getBoundingClientRect();
        if (!r.width || r.right <= width + 1 || getComputedStyle(e).visibility === "hidden") continue;
        let p = e.parentElement;
        while (p && p !== document.body && getComputedStyle(p).overflowX === "visible") p = p.parentElement;
        if (!p || p === document.body) out.push(`${e.tagName.toLowerCase()}.${e.className} is wider than the screen`);
      }
      return out.slice(0, 5);
    });
    expect.soft([...errors.splice(0), ...bad], where).toEqual([]);
    await test.step(where, () => invariants(page));
  };
}

for (const [name, data] of Object.entries(DATA)) for (const scheme of ["light", "dark"] as const) for (const width of [390, 768, 1440]) {
  test.describe(`${name}, ${width}px ${scheme}`, () => {
    test.use({ viewport: { width, height: 900 }, colorScheme: scheme });
    test.slow();
    test("web client", async ({ page }) => {
      const check = watch(page);
      await mockApi(page, data.web);
      for (const path of WEB) {
        await page.goto(path);
        await expect(page.locator("main h1")).toBeVisible();
        await page.waitForLoadState("networkidle");
        await check(path);
      }
    });
    test("plugin", async ({ page }) => {
      const check = watch(page);
      const s = await fakePlugin(page, data.plugin());
      for (const tab of PLUGIN) {
        await page.goto("about:blank");
        await openPlugin(page, tab);
        await expect(page.locator("main h1").first()).toBeVisible();
        if (tab === "pool" && s.accounts.length) await page.getByRole("button", { name: "Expand all" }).click();
        await check(tab);
        if (tab !== "pool" && tab !== "people") continue;
        const rows = page.locator(`main table[aria-label="${tab === "pool" ? "accounts" : "People"}"] [data-row-main], main [data-row-main]`);
        for (let i = 0; i < Math.min(await rows.count(), 6); i++) { // the panel of each account, of the first people
          await rows.nth(i).click();
          await expect(page.locator(".drawer, [data-slot=sheet]")).toBeVisible();
          await check(`${tab}, panel ${i + 1}`);
          await page.keyboard.press("Escape");
          await expect(page.locator(".drawer, [data-slot=sheet]")).toHaveCount(0);
        }
      }
    });
  });
}
