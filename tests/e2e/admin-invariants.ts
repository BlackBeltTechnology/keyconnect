// Page-wide invariants of the admin pages (the same checks as admin-mock.spec.ts), shared by the built-plugin and
// stack L3 specs: no horizontal overflow, aria booleans never empty, axe WCAG 2.2 AA, red destructive actions, drawer
// edits without re-animation or notifications.
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

export async function invariants(page: Page, frame?: string) {
  const root = frame ? page.frameLocator(frame) : null;
  const target = root ? (page.frames().find((f) => f.url().includes("/kc-plugin/")) ?? page.mainFrame()) : page.mainFrame();
  expect(await target.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
  const empty = await target.evaluate(() => [...document.querySelectorAll("[aria-expanded], [aria-selected], [aria-pressed]")]
    .filter((e) => ["aria-expanded", "aria-selected", "aria-pressed"].some((a) => e.hasAttribute(a) && !["true", "false"].includes(e.getAttribute(a)!)))
    .map((e) => e.outerHTML.slice(0, 80)));
  expect(empty, "aria booleans must be true or false").toEqual([]);
  let axe = new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]);
  if (frame) axe = axe.include(frame);
  const res = await axe.analyze();
  expect(res.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`)).toEqual([]);
}

export async function expectDanger(page: Page, selector: string) {
  const [color, danger] = await page.locator(selector).first().evaluate((el) => {
    const probe = document.createElement("span"); probe.style.color = "var(--danger)"; document.body.append(probe);
    const d = getComputedStyle(probe).color; probe.remove(); return [getComputedStyle(el).color, d];
  });
  expect(color).toBe(danger);
}

export async function expectQuietDrawerEdit(page: Page) {
  const running = await page.locator(".drawer").evaluate((d) => d.getAnimations().filter((a) => a.playState === "running").length);
  expect(running, "drawer must not re-animate on an edit").toBe(0);
  await expect(page.locator("#toast-root .toast")).toHaveCount(0);
}

/** The floating "Unsaved changes" bar never hides content (user review of the 9.2 mock): on each of 375/768/1440,
 *  `change` makes the bar show; then the control just changed (`changed`) and, scrolled to the end, the last content
 *  element (`last`) both end above the bar's top. `scroller` is the area the bar floats in (the page or a drawer body). */
export async function expectSavebarClear(page: Page, open: () => Promise<unknown>, change: () => Promise<unknown>, changed: string, last: string, scroller = ".pl-body") {
  for (const [width, height] of [[375, 812], [768, 1024], [1440, 900]]) {
    await page.setViewportSize({ width, height });
    await page.goto("about:blank"); // a fresh page each time (same-URL goto keeps the state)
    await open();
    await change();
    const bar = page.getByRole("region", { name: "Unsaved changes" });
    await expect(bar).toBeVisible();
    const top = async () => (await bar.boundingBox())!.y;
    const bottom = async (sel: string) => { const b = (await page.locator(sel).last().boundingBox())!; return b.y + b.height; };
    await expect.poll(async () => (await bottom(changed)) - (await top()), `${width}px: the changed control ends above the bar`).toBeLessThanOrEqual(0);
    await page.locator(scroller).evaluate((e) => { e.scrollTop = e.scrollHeight; });
    expect(await bottom(last), `${width}px: the last content ends above the bar`).toBeLessThanOrEqual(await top());
  }
}
