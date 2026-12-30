// Page-wide invariants of the admin pages (the same checks as admin-mock.spec.ts), shared by the built-plugin and
// stack L3 specs: no horizontal overflow, aria booleans never empty, axe WCAG 2.2 AA, red destructive actions, drawer
// edits without re-animation or notifications, stacked panels and notes at least the gap tokens apart.
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

/** Waits until opening animations end: a drawer or dialog still fading in has blended, too faint colours. */
export const settled = (page: Page) => page.evaluate(async () => {
  // Base UI starts a popup's fade a frame after it appears: wait until none is about to start, then for the running ones
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  const running = () => document.getAnimations().filter((a) => a.playState !== "finished" && a.effect?.getComputedTiming().endTime !== Infinity);
  do { // again when one ends in the next (a dialog closes, then a button fades back)
    do { await frame(); await frame(); } while (document.querySelector("[data-starting-style]"));
    await Promise.all(running().map((a) => a.finished.catch(() => null)));
    await frame(); await frame();
  } while (running().length);
});

export async function invariants(page: Page, frame?: string) {
  await settled(page);
  const root = frame ? page.frameLocator(frame) : null;
  const target = root ? (page.frames().find((f) => f.url().includes("/kc-plugin/")) ?? page.mainFrame()) : page.mainFrame();
  expect(await target.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
  // a phone zooms out to fit content that is too wide, and innerWidth grows with it: compare with the screen as well
  if (!frame) expect(await target.evaluate(() => document.documentElement.scrollWidth), "page wider than the screen").toBeLessThanOrEqual((page.viewportSize()?.width ?? Infinity) + 1);
  const cut = await target.evaluate(() => [...document.querySelectorAll<HTMLElement>("[data-slot=data-table] th")].filter((h) => h.offsetWidth && getComputedStyle(h).visibility !== "hidden")
    .filter((h) => [...h.querySelectorAll("button")].some((b) => { const r = b.getBoundingClientRect(), c = h.getBoundingClientRect(); return r.left < c.left - 1 || r.right > c.right + 1 || b.scrollWidth > b.clientWidth + 1; })).map((h) => h.innerText.trim()));
  expect(cut, "table headings wider than their column").toEqual([]);
  const empty = await target.evaluate(() => [...document.querySelectorAll("[aria-expanded], [aria-selected], [aria-pressed]")]
    .filter((e) => ["aria-expanded", "aria-selected", "aria-pressed"].some((a) => e.hasAttribute(a) && !["true", "false"].includes(e.getAttribute(a)!)))
    .map((e) => e.outerHTML.slice(0, 80)));
  expect(empty, "aria booleans must be true or false").toEqual([]);
  let axe = new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .exclude("[data-base-ui-focus-guard]"); // Base UI's empty guards around an open list: they hand the focus on at once
  if (frame) axe = axe.include(frame);
  const res = await axe.analyze();
  expect(res.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`)).toEqual([]);
}

/** Bordered blocks that count as panels (ui-contract.md Invariants "Stacked panels"). */
export const PANELS = ".panel, .settings, .callout, .checks, .checks-ok, .oe-aside, .stat-inline";

/** Gaps on the current page below the tokens: a panel and the panel stacked after it (sibling, below, overlapping
 *  horizontally) at least `--space-6`, a panel and the text after it at least `--space-4`. Side-by-side blocks don't
 *  count. Returns one line per gap that is too small. */
export function panelGaps(page: Page): Promise<string[]> {
  return page.evaluate((sel) => {
    const px = (v: string) => { const p = document.createElement("div"); p.style.cssText = `position:absolute;height:var(${v})`;
      document.body.append(p); const h = p.getBoundingClientRect().height; p.remove(); return h; };
    const need = { panel: px("--space-6"), text: px("--space-4") };
    const shown = (e: Element) => { const s = getComputedStyle(e);
      return e.getClientRects().length > 0 && s.visibility !== "hidden" && !["absolute", "fixed", "sticky"].includes(s.position); };
    const name = (e: Element) => `${e.tagName.toLowerCase()}.${[...e.classList].join(".")} "${(e as HTMLElement).innerText.trim().slice(0, 30)}"`;
    const out: string[] = [];
    for (const a of (document.querySelector("main") ?? document.body).querySelectorAll(sel)) {
      if (!shown(a)) continue;
      let b = a.nextElementSibling; while (b && !shown(b)) b = b.nextElementSibling;
      if (!b) continue;
      const isPanel = b.matches(sel);
      if (!isPanel && !(b as HTMLElement).innerText.trim()) continue;
      const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
      if (rb.left >= ra.right || rb.right <= ra.left || rb.top < ra.top + ra.height / 2) continue; // side by side
      const gap = Math.round(rb.top - ra.bottom), min = isPanel ? need.panel : need.text;
      if (gap < min - 0.5) out.push(`${name(a)} -> ${name(b)}: ${gap}px < ${min}px`);
    }
    return out;
  }, PANELS);
}

/** `panelGaps` on every visit at 375, 768 and 1440 px, light and dark. Each visit loads its page (the theme follows
 *  the system setting at load). All failures are reported together. */
export async function expectPanelGaps(page: Page, visits: Array<[string, () => Promise<unknown>]>) {
  const bad: string[] = [];
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    for (const [width, height] of [[375, 812], [768, 1024], [1440, 900]]) {
      await page.setViewportSize({ width, height });
      for (const [where, visit] of visits) {
        await page.goto("about:blank");
        await visit();
        await page.waitForTimeout(150);
        const theme = await page.evaluate(() => document.documentElement.dataset.theme);
        if (theme) expect(theme, `${where}: theme follows the system`).toBe(scheme);
        for (const g of await panelGaps(page)) bad.push(`${scheme} ${width}px ${where}: ${g}`);
      }
    }
  }
  expect(bad, "stacked panels and notes keep the gap tokens (ui-contract.md)").toEqual([]);
}

/** Health rows breathe (user review of the Health page): every visible check row is at least 56px tall, like the
 *  other tables, and its title, summary line and state sit at least `--space-4` apart when on one line. */
export async function expectHealthRows(page: Page) {
  const bad = await page.evaluate(() => {
    const p = document.createElement("div"); p.style.cssText = "position:absolute;width:var(--space-4)"; document.body.append(p);
    const min = p.getBoundingClientRect().width; p.remove();
    const out: string[] = [];
    for (const s of document.querySelectorAll<HTMLElement>(".check > summary, .checks-ok > summary")) {
      if (!s.getClientRects().length) continue;
      const r = s.getBoundingClientRect();
      if (r.height < 56 - 0.5) out.push(`"${s.innerText.trim().slice(0, 30)}" row ${Math.round(r.height)}px < 56px`);
      const parts = [...s.children].filter((c) => !c.matches(".check-chev") && c.getClientRects().length).map((c) => c.getBoundingClientRect());
      for (let i = 1; i < parts.length; i++) {
        const a = parts[i - 1], b = parts[i];
        if (b.top < a.bottom && a.top < b.bottom && b.left - a.right < min - 0.5)
          out.push(`"${s.innerText.trim().slice(0, 30)}" parts ${Math.round(b.left - a.right)}px apart < ${min}px`);
      }
    }
    // an opened check's detail card sits --space-3 below its row, never right under it (user review of Health)
    const q = document.createElement("div"); q.style.cssText = "position:absolute;width:var(--space-3)"; document.body.append(q);
    const gap = q.getBoundingClientRect().width; q.remove();
    for (const d of document.querySelectorAll<HTMLElement>(".check[open]")) {
      const s = d.querySelector(":scope > summary"), b = d.querySelector(":scope > .check-body");
      if (!s || !b || !b.getClientRects().length) continue;
      const g = b.getBoundingClientRect().top - s.getBoundingClientRect().bottom;
      if (g < gap - 0.5) out.push(`"${s.textContent!.trim().slice(0, 30)}" details ${Math.round(g)}px below its row < ${gap}px`);
    }
    return out;
  });
  expect(bad, "Health rows: 56px tall, parts --space-4 apart, details --space-3 below the row").toEqual([]);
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
  await expect(page.locator(".toast, [data-slot=toast]")).toHaveCount(0);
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

/** Opens a page of the plugin from its menu: a column, on a phone a sheet behind "Open menu" (shadcn/ui Sidebar), in the mock a strip. */
export async function pluginNav(page: Page, tab: string) {
  const menu = page.getByRole("button", { name: "Open menu" });
  if (await menu.isVisible()) await menu.click();
  await page.locator(`:is(.pl-nav, [data-sidebar=sidebar]) [data-action="tab"][data-value="${tab}"]`).click();
  await expect(page.locator("[data-slot=sidebar][data-mobile]")).toHaveCount(0);
}

/** The open dialogs or drawers. A toast has the dialog role too (Base UI), and is none. */
export const dialogs = (root: Pick<Page, "locator">) => root.locator("[role=dialog]:not([data-slot=toast], [data-slot=sidebar])");
