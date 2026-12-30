// L3: the web client's group admin pages ("My group") and the join page, on the real pages with
// the shared mock API (group-admin.config.ts: Vite only, no stack). The same tasks and invariants as the approved
// mock's suite (admin-mock.spec.ts "group admin pages", "join page"): no overflow, aria booleans, axe WCAG 2.2 AA,
// red destructive actions, dialogs updating in place without notifications, plain words.
import { tablesAlign } from "./table-align";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { expectPanelGaps } from "./admin-invariants";
import { mockApi, type Overrides } from "./web-api";

const GA: Overrides = { me: { name: "Ana Kovacs", is_group_admin: true } };
const isPhone = (page: Page) => (page.viewportSize()?.width ?? 1440) < 640;
const go = async (page: Page, path: string, o: Overrides = GA) => { const m = await mockApi(page, o); await page.goto(path); return m; };
/** A My group page by its address ("Accounts" is also a Metrics page). */
const navTo = async (page: Page, href: string) => {
  if (isPhone(page)) await page.locator('[data-action="toggle-nav"]').click();
  await page.locator(`a.nav-link[href="${href}"]`).click();
};
/** Activity is not in the menu: Members has the button. */
const openActivity = async (page: Page) => {
  await navTo(page, "/group/members");
  await page.locator('main a[href="/group/audit"]').click();
};

async function invariants(page: Page) {
  await page.waitForTimeout(300); // finite open animations
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
  const empty = await page.evaluate(() => [...document.querySelectorAll("[aria-expanded], [aria-selected], [aria-pressed]")]
    .filter((e) => ["aria-expanded", "aria-selected", "aria-pressed"].some((a) => e.hasAttribute(a) && !["true", "false"].includes(e.getAttribute(a)!)))
    .map((e) => e.outerHTML.slice(0, 80)));
  expect(empty, "aria booleans must be true or false").toEqual([]);
  const touching = await page.evaluate(() => [...document.querySelectorAll("button, a.btn")].flatMap((b) => {
    const n = b.nextElementSibling; if (!n?.matches("button, a.btn")) return [];
    const p = b.getBoundingClientRect(), q = n.getBoundingClientRect();
    return p.width && q.width && b.matches(".btn") && n.matches(".btn") && p.top < q.bottom && q.top < p.bottom && q.left - p.right < 3 ? [`${b.textContent!.trim()} | ${n.textContent!.trim()}: ${q.left - p.right}px`] : [];
  }));
  expect(touching, "buttons side by side keep a gap").toEqual([]);
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).exclude("[data-base-ui-focus-guard]").analyze();
  expect(axe.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`)).toEqual([]);
}
async function expectDanger(page: Page, selector: string) {
  const danger = await page.evaluate(() => {
    const probe = document.createElement("span"); probe.style.color = "var(--danger)"; document.body.append(probe);
    const d = getComputedStyle(probe).color; probe.remove(); return d;
  });
  await expect(page.locator(selector).first()).toHaveCSS("color", danger); // waits: the sortable table replaces the plain one
}
const noToast = (page: Page) => expect(page.locator("#toast-root .toast")).toHaveCount(0);

test.describe("sidebar (5.1)", () => {
  test("group admin: My group · platform with three pages and the role Group admin", async ({ page }) => {
    await go(page, "/metrics");
    if (isPhone(page)) await page.locator('[data-action="toggle-nav"]').click();
    await expect(page.locator(".nav-section", { hasText: "My group · platform" })).toBeVisible();
    for (const [href, l] of [["/group/members", "Members"], ["/group/accounts", "Accounts"], ["/group/sharing", "Sharing rules"]]) await expect(page.locator(`a.nav-link[href="${href}"]`)).toHaveText(l);
    await expect(page.locator('a.nav-link[href="/group/audit"]')).toHaveCount(0);
    await expect(page.locator(".sidebar-foot")).toContainText("Group admin");
  });
  test("member: no My group", async ({ page }) => {
    await go(page, "/metrics", {});
    await expect(page.locator(".nav-section", { hasText: "My group" })).toHaveCount(0);
  });
});

test.describe("group admin pages (5.2-5.4)", () => {
  test("every page opens and passes the invariants", async ({ page }) => {
    await go(page, "/group/members");
    await expect(page.locator("h1")).toHaveText("Members of platform");
    await invariants(page);
    for (const [href, h] of [["/group/accounts", "Accounts"], ["/group/sharing", "Sharing rules"]]) {
      await navTo(page, href);
      await expect(page.locator("h1")).toHaveText(h);
      await invariants(page);
    }
    await openActivity(page);
    await expect(page.locator("h1")).toHaveText("Activity");
    await invariants(page);
  });

  test("members: plain members carry no role badge; only ask-only rows show a red Remove", async ({ page }) => {
    await go(page, "/group/members");
    await expect(page.locator("tbody").first().getByText("Member", { exact: true })).toHaveCount(0);
    await expect(page.locator('[data-action="ga-remove"]')).toHaveCount(1);
    await expectDanger(page, '[data-action="ga-remove"]');
    await expectDanger(page, '[data-action="ga-link-revoke"]');
  });

  test("Invite person: one press, a link that works once, copied and shown once", async ({ page }) => {
    await go(page, "/group/members");
    await page.locator('[data-action="ga-invite"]').click();
    await expect(page.getByRole("dialog").locator("code")).toContainText("/join/");
    await expect(page.getByRole("dialog")).toContainText("It works once");
    await expect(page.getByRole("dialog").locator("input, select")).toHaveCount(0);
    await noToast(page);
    await invariants(page);
    await page.getByRole("dialog").getByRole("button", { name: "Done" }).click();
    await expect(page.locator("main")).not.toContainText("/join/");
    await expect(page.locator("main")).toContainText("Nobody yet");
    await invariants(page);
  });

  test("invite links: options follow the realm maximum; create, shown once, revoke (8.13)", async ({ page }) => {
    await go(page, "/group/members", { ...GA, maxDays: 1 });
    await page.locator('[data-action="ga-link-new"]').click();
    expect(await page.locator("#ln-days option").allTextContents()).toEqual(["1 hour", "1 day"]);
    expect(await page.locator("#ln-uses option").allTextContents()).toEqual(["5 people", "10 people", "25 people", "50 people", "No limit"]);
    await page.locator('[data-action="ga-link-create"]').click();
    await expect(page.getByRole("dialog").locator("code")).toContainText("/join/");
    await page.getByRole("dialog").getByRole("button", { name: "Done" }).click();
    await page.locator('[data-action="ga-link-revoke"]').first().click();
    await expect(page.locator(".badge", { hasText: "Revoked" }).first()).toBeVisible();
    await noToast(page);
  });

  test("spare order: Try first, a strategy, the live preview, save without a notification (5.3, 6.14)", async ({ page }) => {
    await go(page, "/group/sharing");
    const first = page.locator(".oe-preview li").first();
    await expect(first).toContainText(/Claude Pro.*Mei Tanaka.*Answers/s); // most room left
    await page.locator("#go-s-expiring").evaluate((e: HTMLElement) => e.click());
    await expect(first).toContainText(/Claude Max 20x.*Ben Okafor.*Answers/s); // resets first
    await expect(page.getByText("Not saved yet. The preview already uses it.")).toBeVisible();
    await page.locator('[data-change="goPin"]').selectOption("u-mei");
    await expect(page.getByRole("region", { name: "Try first" })).toContainText("Shares Claude Pro");
    await expect(first).toContainText(/Claude Pro.*Mei Tanaka.*Answers/s); // the person tried first
    await page.locator('[data-action="ga-order-save"]').click();
    await expect(page.getByText("Saved. Used for the next new conversation.")).toBeVisible();
    await noToast(page);
    await invariants(page);
  });

  test("spare order: custom builder keeps option buttons on one line; preview speaks plainly", async ({ page }) => {
    await go(page, "/group/sharing");
    await page.locator("#go-s-custom").evaluate((e: HTMLElement) => e.click());
    for (const b of await page.locator(".oe-custom .opts .segmented button").all()) expect((await b.boundingBox())!.height).toBeLessThan(44);
    await expect(page.locator("main")).not.toContainText(/\b429\b|keyconnect_/);
    await invariants(page);
  });

  test("spare order: the preview's note names no side (it sits below the order on a phone; 5.6)", async ({ page }) => {
    await go(page, "/group/sharing");
    await expect(page.locator("main")).toContainText("It follows every change; nothing is sent.");
    await expect(page.locator("main")).not.toContainText("on the left");
  });

  test("dropdowns have a search field: a person to try first is found by typing", async ({ page }) => {
    await go(page, "/group/sharing");
    await page.waitForLoadState("networkidle");
    await page.getByLabel("Person to try first").click();
    const list = page.locator("[data-slot=combobox-content]");
    await expect(list.getByRole("combobox")).toBeFocused();
    await list.getByRole("combobox").fill("mei");
    await expect(list.getByRole("option")).toHaveCount(1);
    await page.keyboard.press("Enter");
    await expect(page.getByRole("region", { name: "Try first" }).locator(".oe-pins")).toContainText("Mei");
    await expect(list).toHaveCount(0);
  });

  test("spare order: one left edge, no text or button outside its panel, room under the choices", async ({ page }) => {
    await go(page, "/group/sharing");
    await page.waitForTimeout(400);
    const r = await page.evaluate(() => {
      const ink = (e: Element) => { const g = document.createRange(); g.selectNodeContents(e); return g.getBoundingClientRect(); };
      const oe = document.querySelector(".oe")!, panel = oe.closest(".panel")!, p = panel.getBoundingClientRect();
      const texts = [...panel.querySelectorAll(".panel-head h3, .panel-sub, .oe-h, .oe-part > p:not(.oe-locked)")].map((e) => Math.round(ink(e).left));
      const boxes = [...panel.querySelectorAll(".oe-pins, .oe-cards, .oe-part > .row .select")].map((e) => Math.round(e.getBoundingClientRect().left));
      const reset = panel.querySelector('[data-action="ga-order-reset"]')!;
      const cards = panel.querySelector(".oe-cards")!, note = cards.nextElementSibling!;
      return { edges: [...new Set([...texts, ...boxes, Math.round(ink(reset).left)])], gap: note.getBoundingClientRect().top - cards.getBoundingClientRect().bottom,
        out: [...panel.querySelectorAll("button, select, p")].filter((e) => { const q = e.getBoundingClientRect(); return q.width && (q.right > p.right - 8 || q.left < p.left); }).map((e) => e.textContent!.trim().slice(0, 30)),
        titles: [...new Set([...panel.querySelectorAll(".oe-card-t")].map((e) => Math.round(ink(e).left)))], badge: (() => { const b = panel.querySelector(".oe-card-t .badge")!, t = document.createRange(); t.selectNode(b.previousSibling!); return b.getBoundingClientRect().left - t.getBoundingClientRect().right; })() };
    });
    expect(Math.max(...r.edges) - Math.min(...r.edges), `left edges: ${r.edges}`).toBeLessThanOrEqual(1);
    expect(r.titles).toHaveLength(1);
    expect(r.gap).toBeGreaterThanOrEqual(8);
    expect(r.badge).toBeGreaterThanOrEqual(6);
    expect(r.out, "outside the panel").toEqual([]);
  });

  test("every table lines up", async ({ page }) => {
    test.skip(isPhone(page), "stacked rows on a phone");
    for (const path of ["/group/members", "/group/accounts", "/group/sharing", "/group/audit", "/api-access", "/download", "/metrics/accounts", "/metrics/people"]) {
      await go(page, path); await page.waitForTimeout(300);
      for (const s of await page.locator(".panel-fold > summary").all()) await s.click();
      await tablesAlign(page);
    }
  });

  test("Desktop app: the lower sections start closed, stay open, and share columns; no commands", async ({ page }) => {
    await go(page, "/download");
    const folds = page.locator(".panel-fold");
    if (!(await page.locator('[data-action="dl-os"][aria-pressed="true"]').count())) await page.locator('[data-action="dl-os"]').first().click();
    await expect(folds).toHaveCount(2);
    await expect(page.locator("#all-downloads table, #server-downloads table")).toHaveCount(2);
    await expect(page.locator("#all-downloads table:visible, #server-downloads table:visible, .panel-fold .copyable:visible"), "closed at first").toHaveCount(0);
    await invariants(page);
    await folds.first().locator("summary").focus();
    await page.keyboard.press("Enter");
    await folds.nth(1).locator("summary").click();
    await page.locator('[data-action="dl-os"][data-value="linux"]').click();
    await expect(page.locator(".panel-fold[open]"), "another system keeps them open").toHaveCount(2);
    await invariants(page);
    const r = await page.evaluate(() => {
      const left = (e: Element) => { const g = document.createRange(); g.selectNodeContents(e); return Math.round(g.getBoundingClientRect().left); };
      const col = (id: string, name: string) => left([...document.querySelectorAll(`#${id} th`)].find((t) => t.textContent!.trim() === name)!);
      return { file: [col("all-downloads", "File"), col("server-downloads", "File")], size: [col("all-downloads", "Size"), col("server-downloads", "Size")],
        cut: [...document.querySelectorAll(".copyable code")].filter((c) => c.scrollWidth > c.clientWidth + 1).map((c) => c.textContent) };
    });
    expect(r.cut, "commands cut off").toEqual([]);
    await expect(page.locator(".panel-fold .copyable")).toHaveCount(0);
    if (isPhone(page)) return;
    expect(Math.abs(r.file[0] - r.file[1])).toBeLessThanOrEqual(1);
    expect(Math.abs(r.size[0] - r.size[1])).toBeLessThanOrEqual(1);
  });

  test("a resize (a phone's keyboard, a turned phone) keeps what was typed", async ({ page }) => {
    await go(page, "/group/accounts");
    await page.locator('[data-action="ga-acct-connect"]').click();
    await page.locator("#ga-name").fill("Team Mistral key");
    const { width, height } = page.viewportSize()!;
    await page.setViewportSize({ width: width - 40, height: height - 250 });
    await page.waitForTimeout(500);
    await expect(page.locator("#ga-name")).toHaveValue("Team Mistral key");
    await expect(page.locator("#ga-name")).toBeFocused();
  });

  test("spare order: a 409 asks to reload", async ({ page }) => {
    await go(page, "/group/sharing", { ...GA, "PUT /api/web/group/settings": () => ({ status: 409, body: { error: { type: "keyconnect_conflict", message: "Changed by someone else, reload", code: 409 } } }) });
    await page.waitForLoadState("networkidle"); // a click in the first milliseconds is overwritten by the loaded order
    await page.locator("#go-s-expiring").evaluate((e: HTMLElement) => e.click());
    await page.locator('[data-action="ga-order-save"]').click();
    await expect(page.getByText("Someone else changed the rules. Reload them, then make your change again.")).toBeVisible();
  });

  test("sharing: default limit is a short select that saves without a notification; one bounds note", async ({ page }) => {
    await go(page, "/group/sharing");
    expect(await page.locator("#def-limit").evaluate((e) => e.getBoundingClientRect().width)).toBeLessThan(200);
    await page.locator("#def-limit").selectOption("40");
    await expect(page.locator("#def-limit")).toHaveValue("40");
    await noToast(page);
    await expect(page.getByText("The others come from your realm admin.")).toHaveCount(1);
  });

  test("audit: words only, including what the page itself wrote", async ({ page }) => {
    await go(page, "/group/members");
    await page.locator('[data-action="ga-link-new"]').click();
    await page.locator('[data-action="ga-link-create"]').click();
    await page.getByRole("dialog").getByRole("button", { name: "Done" }).click();
    await openActivity(page);
    const first = page.locator("tbody tr").first();
    await expect(first).toContainText("Invite link created");
    await expect(first).toContainText("up to 10 people");
    await expect(page.locator("main")).not.toContainText(/\bil-|\bheadroom\b|\bu-ana\b/);
    await expect(page.locator("main")).toContainText("Joined through invite link · Ana Kovacs's link of");
  });

  test("stacked rows label cells in plain words", async ({ page }) => {
    await go(page, "/group/members");
    for (const [label, open] of [["Members", () => navTo(page, "/group/members")], ["Accounts", () => navTo(page, "/group/accounts")], ["Activity", () => openActivity(page)]] as const) {
      await open();
      await expect(page.locator("h1")).toContainText(label);
      const labels = await page.locator("td[data-label]").evaluateAll((els) => els.map((e) => e.getAttribute("data-label")!));
      expect(labels.filter((l) => /[<>"=]/.test(l)), label).toEqual([]);
    }
  });

  test("phone: row actions under the text and touch size; dialog buttons stay in view", async ({ page }) => {
    test.skip(!isPhone(page), "phone only");
    await go(page, "/group/members");
    const row = page.locator("tbody tr", { hasText: "Sofia Brandt" });
    const t = (await row.locator("td").first().boundingBox())!;
    const a = (await row.locator('[data-action="ga-remove"]').boundingBox())!;
    expect(a.y).toBeGreaterThanOrEqual(t.y + t.height - 1);
    for (const sel of ['[data-action="ga-remove"]', '[data-action="ga-link-revoke"]']) {
      expect((await page.locator(sel).first().boundingBox())!.height, sel).toBeGreaterThanOrEqual(44);
    }
    await page.locator('[data-action="ga-invite"]').click();
    await expect(page.getByRole("dialog").locator("code")).toContainText("/join/");
    const done = (await page.getByRole("dialog").getByRole("button", { name: "Done" }).boundingBox())!;
    expect(done.y + done.height).toBeLessThanOrEqual(page.viewportSize()!.height);
  });
});

// web-frontend "Every table sorts and filters by column": the headings are hidden on a phone
test.describe("tables on a phone", () => {
  test("People: Sort by and Filter sit above the rows and work", async ({ page }) => {
    test.skip(!isPhone(page), "phone only");
    await page.setViewportSize({ width: 375, height: 812 });
    await go(page, "/metrics/people");
    const table = page.locator('[data-slot="data-table"]');
    await expect(table.locator("thead")).toBeHidden();
    const sort = table.getByLabel("Sort by"), filter = table.getByRole("button", { name: "Filter", exact: true });
    await expect(sort).toBeVisible();
    await expect(filter).toBeVisible();
    expect((await filter.boundingBox())!.y).toBeLessThan((await table.locator("tbody tr").first().boundingBox())!.y);
    await sort.click();
    await page.getByRole("option", { name: "Cost" }).click();
    await expect(table.locator("tbody tr").first()).toContainText("Ben Ortiz");
    await filter.click();
    await page.getByLabel("Requests from").fill("400");
    await expect(page.getByText("2 of 5 shown")).toBeVisible();
    await invariants(page);
  });
});

test.describe("join page (8.1)", () => {
  const TOKEN = "q8Zt3VnR0mKa7xYc2LwP5eJh9sGd1BfU4oNiTyE6Hk";
  const JOIN = { token: TOKEN, info: { group: "design", inviter: "Kenji Sato", already_member: false, has_home: true } };
  test("signed in: who you are, one full-width Join button; the token leaves the address bar", async ({ page }) => {
    await go(page, `/join/${TOKEN}`, { join: JOIN });
    await expect(page.locator("h1")).toHaveText("Kenji Sato invited you to the design group");
    expect(new URL(page.url()).pathname).toBe("/join");
    const b = (await page.getByRole("button", { name: "Join design" }).boundingBox())!;
    const c = (await page.locator(".login-card .panel-body").boundingBox())!;
    expect(b.height).toBeGreaterThanOrEqual(44);
    expect(b.width).toBeGreaterThan(c.width - 48);
    await invariants(page);
  });
  test("signed out: create an account or sign in; bad link: one message", async ({ page }) => {
    await go(page, `/join/${TOKEN}`, { join: JOIN, signedOut: true });
    await expect(page.getByRole("button", { name: "Create account" })).toBeVisible();
    await expect(page.getByRole("button", { name: "I already have an account" })).toBeVisible();
    await invariants(page);
    await go(page, "/join/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx", { join: JOIN });
    await expect(page.getByText("This invite link is invalid or has expired")).toBeVisible();
    await invariants(page);
  });
});

// ------------------------------------------------------------------ group accounts (9.10, the approved mock's page)
test.describe("group accounts (9.10)", () => {
  const open = async (page: Page) => { await go(page, "/group/members"); await navTo(page, "/group/accounts"); await expect(page.locator("h1")).toHaveText("Accounts"); };
  // the group's own accounts; members' accounts are listed under them
  const own = (page: Page) => page.locator('.table-wrap[aria-label="Group accounts"]');
  const dialog = (page: Page) => page.locator("#overlay-root .modal, [data-slot=dialog]");

  test("list: needs sign-in first with Sign in again, Managed by, Disconnect red; invariants", async ({ page }) => {
    await open(page);
    const first = own(page).locator("tbody tr").first();
    await expect(first).toContainText("Team Claude");
    await expect(first.locator('[data-action="ga-acct-relogin"]')).toHaveText("Sign in again");
    await expect(page.locator("main")).toContainText("Managed by");
    await invariants(page);
  });

  test("a row shows one More button, Sign in again only when needed; they line up inside the panel", async ({ page }) => {
    await open(page);
    const wide = page.viewportSize()!.width;
    for (const width of wide > 640 ? [1440, 1210, 1024] : [wide]) {
      await page.setViewportSize({ width, height: 800 });
      await expect(own(page).locator("tbody .ga-actions .btn:visible")).toHaveCount(await own(page).locator("tbody tr").count() + 1);
      const r = await page.locator("tbody [data-row-menu]").evaluateAll((els) => els.map((e) => { const b = e.getBoundingClientRect(); return { x: Math.round(b.x), over: b.right - e.closest(".panel")!.getBoundingClientRect().right }; }));
      expect(new Set(r.map((b) => b.x)).size, `More x per row at ${width}`).toBe(1);
      expect(Math.max(...r.map((b) => b.over)), `inside the panel at ${width}`).toBeLessThanOrEqual(0);
      if (width <= 640) continue;
      const flush = await page.evaluate(() => { const th = [...document.querySelectorAll('[aria-label="Group accounts"] th')].at(-1)!, g = document.createRange(); g.selectNodeContents(th); return g.getBoundingClientRect().right - document.querySelector("tbody [data-row-menu] svg")!.getBoundingClientRect().right; });
      expect(Math.abs(flush), "the dots end where the heading ends").toBeLessThanOrEqual(1);
      const [head, sel] = await page.evaluate(() => { const th = [...document.querySelectorAll('[aria-label="Group accounts"] th')].find((t) => t.textContent!.includes("Others stop at"))!; const g = document.createRange(); g.selectNodeContents(th); return [g.getBoundingClientRect().left, document.querySelector("tbody .select-sm")!.getBoundingClientRect().left]; });
      expect(Math.abs(head - sel)).toBeLessThanOrEqual(1);
    }
  });

  test("the More menu: opens, closes on a second press, Escape and outside; keyboard; Disconnect last and red", async ({ page }) => {
    await open(page);
    const more = page.getByRole("button", { name: "More actions for Team OpenAI key" }), menu = page.getByRole("menu");
    await more.click();
    await expect(page.getByRole("menuitem")).toHaveText(["Rename", "Pause", "Disconnect"]);
    await expectDanger(page, '[role="menuitem"]:last-of-type');
    const axe = await new AxeBuilder({ page }).include('[role="menu"]').withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(axe.violations.map((v) => v.id)).toEqual([]);
    await more.click();
    await expect(menu).toHaveCount(0);
    await more.click();
    await expect(menu).toBeFocused(); // one frame after it opens
    await page.keyboard.press("Escape");
    await expect(menu).toHaveCount(0);
    await expect(more).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(menu).toBeFocused(); // one frame after it opens
    await page.keyboard.press("ArrowDown");
    await expect(page.getByRole("menuitem", { name: "Rename" })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.locator("#ga-rename")).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);
    await more.click();
    await page.locator("h1").click();
    await expect(menu).toHaveCount(0);
  });

  test("connect an API key: saved at 100%, no notification", async ({ page }) => {
    await open(page);
    await page.locator('[data-action="ga-acct-connect"]').click();
    await page.locator("#ga-name").fill("Team Mistral key");
    await page.locator('[data-action="ga-acct-next"]').click();
    await expect(dialog(page)).toContainText("Paste the API key");
    await page.locator("#ga-f-api_key").fill("sk-test-not-a-real-key");
    await page.locator('[data-action="ga-acct-next"]').click();
    await expect(dialog(page)).toContainText("Team Mistral key is connected");
    await invariants(page);
    await dialog(page).getByRole("button", { name: "Done" }).click();
    await expect(own(page).locator("tbody tr", { hasText: "Team Mistral key" }).locator("select")).toHaveValue("100");
    await noToast(page);
  });

  test("Claude: terms warning with Continue and Cancel, then paste the address", async ({ page }) => {
    await open(page);
    await page.locator('[data-action="ga-acct-connect"]').click();
    await page.locator("#ga-provider").selectOption("claude");
    await page.locator('[data-action="ga-acct-next"]').click();
    await expect(dialog(page)).toContainText("A personal plan used by a whole group may break Claude's terms and get the plan blocked.");
    await expect(dialog(page).getByRole("button", { name: "Cancel" })).toBeVisible();
    await invariants(page);
    await page.locator('[data-action="ga-acct-terms-ok"]').click();
    await expect(dialog(page).getByRole("link", { name: "Continue with Claude" })).toHaveAttribute("href", /^keyconnect:\/\/signin\?server=/);
    await invariants(page);
    await dialog(page).getByRole("button", { name: "Paste the address instead" }).click();
    await expect(dialog(page).locator('a[target="_blank"]')).toHaveAttribute("rel", /noopener/);
    await invariants(page);
    await page.locator("#signin-url").fill("http://localhost:54545/callback?code=abc&state=xyz");
    await dialog(page).getByRole("button", { name: "Connect" }).click();
    await expect(dialog(page)).toContainText("is connected");
  });

  test("Claude through the desktop app: the page finishes by itself (D32)", async ({ page }) => {
    await go(page, "/group/accounts", { ...GA, groupAppFinishes: true });
    await page.locator('[data-action="ga-acct-relogin"]').click();
    const link = dialog(page).getByRole("link", { name: "Continue with Claude" });
    await link.evaluate((a) => a.addEventListener("click", (e) => e.preventDefault())); // no app on the test computer
    await link.click();
    await expect(dialog(page)).toContainText("Finish in your browser");
    await invariants(page);
    await expect(dialog(page)).toContainText("Team Claude is signed in again", { timeout: 8000 });
  });

  test("Copilot: device code, finishes on its own", async ({ page }) => {
    await open(page);
    await page.locator('[data-action="ga-acct-connect"]').click();
    await page.locator("#ga-provider").selectOption("copilot");
    await page.locator('[data-action="ga-acct-next"]').click();
    await page.locator('[data-action="ga-acct-terms-ok"]').click();
    await expect(dialog(page)).toContainText("KQ7M-4TZP");
    await invariants(page);
    await expect(dialog(page)).toContainText("is connected", { timeout: 5000 });
  });

  test("a sign-in page that is not https is never a link (security review 3.3)", async ({ page }) => {
    await go(page, "/group/accounts", { ...GA, groupLoginNoLink: true });
    await page.locator('[data-action="ga-acct-relogin"]').click();
    await expect(dialog(page)).toContainText("The provider sent no safe sign-in page");
    await expect(dialog(page).locator("a")).toHaveCount(0);
  });

  test("phone: row actions keep the touch size", async ({ page }) => {
    test.skip(!isPhone(page), "phone only");
    await open(page);
    await page.locator("[data-row-menu]").first().click();
    for (const sel of ['[data-action="ga-acct-relogin"]', "[data-row-menu]", '[role="menuitem"]']) {
      expect((await page.locator(sel).first().boundingBox())!.height, sel).toBeGreaterThanOrEqual(44);
    }
  });

  test("sign in again, pause, rename and disconnect save on their own", async ({ page }) => {
    await open(page);
    await page.locator('[data-action="ga-acct-relogin"]').click();
    await dialog(page).getByRole("button", { name: "Paste the address instead" }).click();
    await page.locator("#signin-url").fill("http://localhost:54545/callback?code=abc&state=xyz");
    await dialog(page).getByRole("button", { name: "Connect" }).click();
    await expect(dialog(page)).toContainText("Team Claude is signed in again");
    await dialog(page).getByRole("button", { name: "Done" }).click();
    const row = own(page).locator("tbody tr", { hasText: "Team OpenAI key" });
    const pick = async (r: typeof row, name: string) => { await r.locator("[data-row-menu]").click(); await page.getByRole("menuitem", { name }).click(); };
    await pick(row, "Pause");
    await expect(row).toContainText("Paused");
    await pick(row, "Rename");
    await page.locator("#ga-rename").fill("Team GPT");
    await page.locator('[data-action="ga-acct-rename-ok"]').click();
    const renamed = own(page).locator("tbody tr", { hasText: "Team GPT" });
    await pick(renamed, "Disconnect");
    await expect(dialog(page)).toContainText("Disconnect Team GPT?");
    await page.locator('[data-action="ga-acct-disconnect-ok"]').click();
    await expect(page.locator("tbody tr", { hasText: "Team GPT" })).toHaveCount(0);
    await noToast(page);
  });
});

// ui-contract.md Invariants "Stacked panels" (user review of the Health page): the My group pages, 375/768/1440, light
// and dark.
test.describe("spacing between stacked panels and notes", () => {
  test("every My group page keeps the gap tokens", async ({ page }) => {
    test.skip(test.info().project.name !== "desktop-light", "sweeps every width and theme itself");
    test.setTimeout(240_000);
    await mockApi(page, GA);
    await expectPanelGaps(page, ["/group/members", "/group/accounts", "/group/sharing", "/group/audit"]
      .map((path) => [path, () => page.goto(path)] as [string, () => Promise<unknown>]));
  });
});

test.describe("keyboard in the web client's dialogs", () => {
  const OPENERS: [string, string][] = [["/group/members", '[data-action="ga-invite"]'], ["/group/members", '[data-action="ga-link-new"]'], ["/group/members", '[data-action="ga-remove"]'], ["/group/accounts", '[data-action="ga-acct-connect"]'],
    ["/group/accounts", '[data-action="ga-acct-relogin"]'], ["/api-access", '[data-action="api-new-key"]'], ["/api-access", '[data-action="api-revoke"]']];
  const dialog = (page: Page) => page.locator("[role=dialog]:not([data-slot=toast])");
  for (const [path, opener] of OPENERS) test(`${path}, ${opener}: Tab stays inside, Escape returns to the button`, async ({ page }) => {
    await go(page, path);
    const from = page.locator(opener).first();
    await expect(page.locator("main .island").first()).toBeVisible(); // the tables are drawn
    await from.focus();
    await page.keyboard.press("Enter");
    if (opener.includes("relogin")) await expect(dialog(page).getByRole("link", { name: "Continue with Claude" })).toBeVisible();
    await expect(dialog(page)).toHaveCount(1);
    const inside = () => page.evaluate(() => { const a = document.activeElement!; return !!a.closest("[role=dialog]") || a.matches("[data-base-ui-focus-guard]"); });
    await expect.poll(inside).toBe(true);
    for (const step of ["Tab", "Shift+Tab"]) for (let i = 0; i < 10; i++) { await page.keyboard.press(step); expect(await inside(), `${step} ${i + 1}`).toBe(true); }
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);
    await expect(from).toBeFocused();
  });

  test("a row menu's dialog returns to the row's More button, also after the rename", async ({ page }) => {
    await go(page, "/group/accounts");
    const more = page.getByRole("button", { name: "More actions for DeepSeek for builds" });
    await more.focus();
    await page.keyboard.press("Enter");
    await page.getByRole("menuitem", { name: "Disconnect" }).press("Enter");
    await expect(dialog(page)).toContainText("Disconnect DeepSeek for builds?");
    await page.keyboard.press("Escape");
    await expect(more).toBeFocused();
  });

  test("the phone menu: Tab stays inside, Escape and a tap beside it close it, focus returns to the menu button", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await go(page, "/api-access");
    const button = page.getByRole("button", { name: "Open navigation" }), menu = page.locator("nav.sidebar");
    await expect(page.locator("main .island").first()).toBeVisible();
    await expect(menu).toBeHidden(); // closed: Tab does not go through it unseen
    await button.focus();
    await page.keyboard.press("Enter");
    await expect(menu).toBeVisible();
    const inside = () => page.evaluate(() => !!document.activeElement!.closest("nav.sidebar"));
    expect(await inside()).toBe(true);
    const stops = await menu.locator("a, button").count();
    for (const step of ["Tab", "Shift+Tab"]) for (let i = 0; i < stops + 2; i++) { await page.keyboard.press(step); expect(await inside(), `${step} ${i + 1}`).toBe(true); }
    const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(axe.violations.map((v) => v.id)).toEqual([]);
    await page.keyboard.press("Escape");
    await expect(menu).toBeHidden();
    await expect(button).toBeFocused();
    await button.click();
    await page.mouse.click(375, 500);
    await expect(menu).toBeHidden();
    await expect(button).toBeFocused();
    await button.click();
    await page.setViewportSize({ width: 1200, height: 844 }); // turned or widened: the page works again
    await expect(page.locator(".shell")).toHaveAttribute("data-nav", "closed");
  });
});
