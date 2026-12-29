// Every table of a page lines up (user review "align all similar"): the words of a status column start together, a
// column's first line starts where the others do, and row actions end where their heading ends.
import { expect, type Page } from "@playwright/test";

export async function tablesAlign(page: Page) {
  const bad = await page.evaluate(() => {
    const out: string[] = [];
    const text = (el: Element) => {
      const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) {
        const p = n.parentElement!;
        if (!n.textContent!.trim() || !p.offsetParent || p.closest(".sr-only, select, .avatar")) continue;
        const g = document.createRange(); g.selectNodeContents(n); const q = g.getBoundingClientRect();
        if (q.width) return q;
      }
      return null;
    };
    const spread = (xs: number[]) => (xs.length ? Math.max(...xs) - Math.min(...xs) : 0);
    for (const t of document.querySelectorAll<HTMLElement>("table.table")) {
      if (!t.offsetParent || getComputedStyle(t.querySelector("thead") || t).display === "none") continue;
      [...t.querySelectorAll("thead th")].forEach((th, i) => {
        const name = `${t.querySelector("caption")?.textContent || "table"} / ${th.textContent!.trim()}`, right = getComputedStyle(th).textAlign === "right";
        const cells = [...t.querySelectorAll("tbody tr")].map((r) => r.children[i]).filter((c) => c?.textContent!.trim());
        const at = cells.map(text).filter((q) => q !== null).map((q) => (right ? q.right : q.left));
        const h = text(th);
        if (right && h && cells.some((c) => c.querySelector("button"))) at.push(h.right);
        if (cells.some((c) => c.querySelector("[data-row-menu]"))) return; // checked by its own test
        if (spread(at) > 1.5) out.push(`${name}: ${at.map((x) => Math.round(x))}`);
        if (/^(status|result)$/i.test(th.textContent!.trim()) && right) out.push(`${name}: a status column starts at the left`);
      });
    }
    return out;
  });
  expect(bad, `columns out of line on ${page.url()}`).toEqual([]);
}
