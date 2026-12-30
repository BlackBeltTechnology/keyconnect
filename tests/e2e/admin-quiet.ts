// One named test per UI issue raised in review (change group-admins-and-admin-plugin, task 8.11), registered by both
// admin-mock.spec.ts (mock) and plugin-built.spec.ts (built plugin) so the same issue list runs on both. Maps 1:1 to
// admin-plugin "Admin pages stay quiet and open rows by click" and the web-frontend quiet-page scenarios (the group
// admin pages' own tests stay in admin-mock.spec.ts: "edits that are already visible raise no notification",
// "dialog steps and validation re-render in place").
import { expect, test, type Page } from "@playwright/test";
import { expectHealthRows, expectQuietDrawerEdit, invariants, pluginNav } from "./admin-invariants";

type Open = (page: Page, tab: string) => Promise<void>;

/** Ids the admin never reads: user, group, account and invite-link ids of the data sets. */
const ID = /\b(?:u|g|a|il|gift)-[a-z][a-z0-9-]*|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}\b/i;

/** A provider panel's header button: the mock and the Models page, or the React Accounts page. */
const TOGGLE = ".prov-toggle, [data-slot=provider-toggle]";
export function reviewIssueTests(open: Open) {
  const person = async (page: Page, id: string) => {
    await page.locator(`tbody tr:has([data-id="${id}"]) td`).nth(1).click();
    await expect(page.locator(".drawer")).toBeVisible();
    await page.waitForTimeout(350); // the one open animation
  };

  test("8.11 row click: a click anywhere on a list row opens its details", async ({ page }) => {
    await open(page, "people");
    await person(page, "u-bob"); // the email cell, not a button
    await expect(page.locator(".drawer")).toContainText("Bob");
    await page.keyboard.press("Escape");
    await expect(page.locator(".drawer")).toHaveCount(0);
    await page.locator('tbody tr:has([data-id="u-ana"]) [data-row-main]').focus(); // the row's own control: Enter opens it
    await page.keyboard.press("Enter");
    await expect(page.locator(".drawer")).toContainText("Ana");
  });

  test("8.11 no notification for a visible edit: the drawer chip is the only feedback", async ({ page }) => {
    await open(page, "people");
    await person(page, "u-ana");
    await page.locator('.drawer [data-action="pdMenu"][data-menu="ask"]').click();
    await page.getByRole("menuitem", { name: "design" }).click();
    await expect(page.locator('.drawer [data-tagset="ask"] .tag')).toContainText("design");
    await expect(page.locator(".toast, [data-slot=toast]")).toHaveCount(0);
  });

  test("8.11 drawer stays open without replaying its animation on update", async ({ page }) => {
    await open(page, "people");
    await person(page, "u-ana");
    const drawer = page.locator(".drawer");
    const before = await drawer.boundingBox();
    await page.locator('.drawer [data-action="pdMenu"][data-menu="ask"]').click();
    await page.getByRole("menuitem", { name: "design" }).click();
    await expect(page.locator('.drawer [data-tagset="ask"] .tag')).toContainText("design");
    await expectQuietDrawerEdit(page);
    expect(await drawer.boundingBox()).toEqual(before); // same place and size: not re-mounted
  });

  test("8.11 highlighted row: an open health check stays distinct from its detail card, also on hover", async ({ page }) => {
    await open(page, "health");
    const check = page.locator("details.check").first();
    if (!(await check.evaluate((d) => (d as HTMLDetailsElement).open))) await check.locator("> summary").click();
    await page.mouse.move(0, 0);
    await check.locator("> summary").hover();
    const [summaryBg, bodyBg, bodyBorder] = await check.evaluate((d) => {
      const s = getComputedStyle(d.querySelector(":scope > summary")!);
      const b = getComputedStyle(d.querySelector(":scope > .check-body")!);
      return [s.backgroundColor, b.backgroundColor, parseFloat(b.borderTopWidth)];
    });
    expect(summaryBg !== bodyBg || bodyBorder >= 1, "hovered header and detail card must not meld").toBe(true);
    expect(bodyBorder).toBeGreaterThanOrEqual(1);
  });

  test("8.11 group tabs: one row with '+' at its end, no scroll bar", async ({ page }) => {
    await open(page, "groups");
    const list = page.getByRole("tablist", { name: "Groups" });
    const tabs = list.getByRole("tab");
    await expect(tabs).toHaveCount(3);
    const add = page.locator("[data-grp-add]");
    const tops = [...await tabs.evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().top))), Math.round((await add.boundingBox())!.y)];
    expect(Math.max(...tops) - Math.min(...tops), "tabs and '+' share one row").toBeLessThanOrEqual(8);
    const last = (await tabs.last().boundingBox())!;
    expect((await add.boundingBox())!.x, "'+' follows the last tab").toBeGreaterThanOrEqual(last.x + last.width - 1);
    expect(await list.evaluate((e) => e.scrollHeight - e.clientHeight)).toBeLessThanOrEqual(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
  });

  test("8.11 no inner scroll bars: no tab strip, panel or drawer body scrolls by itself", async ({ page }) => {
    for (const tab of ["groups", "pool", "people", "keys", "requests", "health", "audit"]) {
      await open(page, tab);
      const scrollers = await page.evaluate(() => [...document.querySelectorAll("body *")].filter((e) => {
        const c = getComputedStyle(e);
        return (e as HTMLElement).offsetParent && /(auto|scroll)/.test(c.overflowY) && e.scrollHeight > e.clientHeight + 1 && e.clientHeight < 120;
      }).map((e) => e.className));
      expect(scrollers, tab).toEqual([]);
    }
  });

  test("8.11 collapsed providers: every provider panel starts closed", async ({ page }) => {
    await open(page, "pool");
    const toggles = page.locator(TOGGLE);
    await expect(toggles.first()).toBeVisible();
    const n = await toggles.count();
    expect(n).toBeGreaterThan(0);
    await expect(page.locator(`:is(${TOGGLE})[aria-expanded="true"]`)).toHaveCount(0);
    await expect(page.locator(".prov-panel .panel-body[hidden], [data-slot=provider-panel] [hidden]")).toHaveCount(n);
  });

  test("8.16 opening a panel or a row never moves the page: the scroll position stays", async ({ page }) => {
    for (const tab of ["pool", "models"]) {
      await open(page, tab);
      const heads = page.locator(TOGGLE);
      await expect(heads.first()).toBeVisible();
      for (let i = 0; i < await heads.count(); i++) {
        const head = heads.nth(i);
        await head.scrollIntoViewIfNeeded();
        const y = (await head.boundingBox())!.y;
        await head.click();
        expect(Math.abs((await head.boundingBox())!.y - y), `${tab}, panel ${i}`).toBeLessThanOrEqual(1);
      }
      // a drawer opened and closed from a scrolled page leaves the page where it was
      const main = page.locator("#main");
      const row = main.locator("[data-row-main]").last();
      await row.scrollIntoViewIfNeeded();
      const top = await main.evaluate((e) => e.scrollTop);
      await row.click();
      await expect(page.locator(".drawer, [data-slot=sheet]")).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(page.locator(".drawer, [data-slot=sheet]")).toHaveCount(0);
      expect(await main.evaluate((e) => e.scrollTop), `${tab}, after the drawer`).toBe(top);
      // another page still starts at its top
      await pluginNav(page, "people");
      expect(await main.evaluate((e) => e.scrollTop)).toBe(0);
    }
  });

  test("8.17 a click updates only what changed: the rest of the page is not rebuilt (no flash)", async ({ page }) => {
    // tags every element on the page, then counts how many of them are gone after the click
    const tag = (sel: string) => page.evaluate((q) => { (window as any).kcTagged = [...document.querySelectorAll(q)]; }, sel);
    const gone = () => page.evaluate(() => (window as any).kcTagged.filter((e: Element) => !e.isConnected).map((e: Element) => e.outerHTML.slice(0, 120)));
    for (const tab of ["pool", "models"]) {
      await open(page, tab);
      await expect(page.locator(TOGGLE).first()).toBeVisible();
      await tag("#app *:not(.prov-head b):not([data-slot=provider-head] b):not([data-slot=provider-head] [data-slot=badge], [data-slot=provider-head] [data-slot=badge] *)"); // a panel's own "needs attention" label changes when it opens
      await page.locator(TOGGLE).first().click();
      await expect(page.locator(TOGGLE).first()).toHaveAttribute("aria-expanded", "true");
      expect(await gone(), `${tab}, open a panel`).toEqual([]);
    }
    await open(page, "people");
    await expect(page.locator("tbody tr").first()).toBeVisible();
    // the first visit swaps each plain table once, when the table code has loaded (the mock has none to swap)
    await expect(page.locator('[data-island^="table:"]:not(:has(> .island))')).toHaveCount(0);
    await tag("#app *");
    await person(page, "u-ana");
    expect(await gone(), "open a drawer").toEqual([]);
    await tag("#app *, .overlay, .drawer, .drawer h2");
    await page.locator('.drawer [data-action="pdMenu"][data-menu="ask"]').click();
    expect(await gone(), "a menu inside the drawer").toEqual([]);
  });

  test("8.11 Pause only: a provider offers Pause, never Stop, Disable or Remove", async ({ page }) => {
    await open(page, "pool");
    const heads = page.locator(".prov-head, [data-slot=provider-head]");
    await expect(heads.first()).toBeVisible();
    const n = await heads.count();
    for (let i = 0; i < n; i++) {
      const labels = await heads.nth(i).locator(`button:not(${TOGGLE})`).evaluateAll((bs) => bs.map((b) => (b.textContent ?? "").trim()));
      expect(labels.filter((l) => /^(Pause|Resume)$/.test(l)).length, `provider ${i}`).toBe(1);
      expect(labels.filter((l) => /stop|disable|remove|disconnect|delete/i.test(l)), `provider ${i}`).toEqual([]);
    }
  });

  test("8.11 no waiting list: People lists members only", async ({ page }) => {
    await open(page, "people");
    await expect(page.getByText(/waiting for a group/i)).toHaveCount(0);
    await expect(page.getByText("No group", { exact: true })).toHaveCount(0);
    await expect(page.locator("tbody tr").first()).toBeVisible();
  });

  test("8.11 ask in any group with '+': any number, until every other group is added", async ({ page }) => {
    await open(page, "people");
    await person(page, "u-ana");
    const plus = page.locator('.drawer [data-action="pdMenu"][data-menu="ask"]');
    const tags = page.locator('.drawer [data-tagset="ask"] .tag');
    await plus.click();
    await page.getByRole("menuitem", { name: "design" }).click();
    await plus.click();
    await page.getByRole("menuitem", { name: "data" }).click();
    await expect(tags).toHaveText(["design", "data"]);
    await expect(plus).toHaveCount(0);
  });

  test("8.11 health issues first: failing checks sit above the folded healthy ones", async ({ page }) => {
    await open(page, "health");
    const attention = page.locator(".checks .check");
    await expect(attention.first()).toBeVisible();
    const ok = page.locator(".checks-ok");
    await expect(ok).not.toHaveAttribute("open", "");
    const a = (await attention.first().boundingBox())!, o = (await ok.boundingBox())!;
    expect(a.y, "issues come before the healthy checks").toBeLessThan(o.y);
    await expectHealthRows(page);
  });

  test("8.11 ids never shown: no user, group, account or link id in the page text", async ({ page }) => {
    // (Audit is left out: it records refused attempts against their subject, link ids included.)
    for (const tab of ["groups", "pool", "people", "keys", "requests"]) {
      await open(page, tab);
      if (tab === "pool") await page.getByRole("button", { name: "Expand all" }).click();
      const text = await page.locator("main, .pl-main, body").first().innerText();
      expect(text.match(ID)?.[0] ?? null, `${tab} page text`).toBeNull();
    }
    await open(page, "people");
    await person(page, "u-ana");
    expect((await page.locator(".drawer").innerText()).match(ID)?.[0] ?? null, "person drawer text").toBeNull();
    await invariants(page);
  });
}
