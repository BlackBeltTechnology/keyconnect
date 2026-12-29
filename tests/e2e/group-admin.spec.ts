// L3: the web client's group admin pages ("My group"), the invitation card and the join page, on the real pages with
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
const nav = async (page: Page, label: string) => {
  if (isPhone(page)) await page.locator('[data-action="toggle-nav"]').click();
  await page.locator("a.nav-link", { hasText: label }).click();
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
  const [color, danger] = await page.locator(selector).first().evaluate((el) => {
    const probe = document.createElement("span"); probe.style.color = "var(--danger)"; document.body.append(probe);
    const d = getComputedStyle(probe).color; probe.remove(); return [getComputedStyle(el).color, d];
  });
  expect(color).toBe(danger);
}
const noToast = (page: Page) => expect(page.locator("#toast-root .toast")).toHaveCount(0);

test.describe("sidebar (5.1)", () => {
  test("group admin: My group · platform with five pages and the role Group admin", async ({ page }) => {
    await go(page, "/metrics");
    if (isPhone(page)) await page.locator('[data-action="toggle-nav"]').click();
    await expect(page.locator(".nav-section", { hasText: "My group · platform" })).toBeVisible();
    for (const l of ["Members", "Group accounts", "Spare order", "Sharing", "Audit"]) await expect(page.locator("a.nav-link", { hasText: l })).toBeVisible();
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
    for (const [label, h] of [["Spare order", "Spare order"], ["Sharing", "Sharing in platform"], ["Audit", "Audit"]]) {
      await nav(page, label);
      await expect(page.locator("h1")).toHaveText(h);
      await invariants(page);
    }
  });

  test("members: plain members carry no role badge; only ask-only rows show a red Remove", async ({ page }) => {
    await go(page, "/group/members");
    await expect(page.locator("tbody").first().getByText("Member", { exact: true })).toHaveCount(0);
    await expect(page.locator('[data-action="ga-remove"]')).toHaveCount(1);
    await expectDanger(page, '[data-action="ga-remove"]');
    await expectDanger(page, '[data-action="ga-link-revoke"]');
  });

  test("Add person: inline validation, steps in place, the link to copy, once", async ({ page }) => {
    await go(page, "/group/members");
    await page.locator('[data-action="ga-add"]').click();
    await page.waitForTimeout(350);
    await page.locator('[data-action="ga-lookup"]').click();
    await expect(page.getByRole("dialog")).toContainText("Enter an email like");
    await page.locator("#add-email").fill("lea.roth@northwind.dev");
    await page.locator('[data-action="ga-lookup"]').click();
    await expect(page.getByRole("dialog")).toContainText("Copy it now and send it to lea.roth@northwind.dev.");
    const running = await page.locator("#overlay-root .modal, #overlay-root .overlay").evaluateAll((els) => els.flatMap((d) => d.getAnimations().filter((a) => a.playState === "running")).length);
    expect(running, "dialog must not re-animate between steps").toBe(0);
    await expect(page.getByRole("dialog").locator("code")).toContainText("/join/");
    await noToast(page);
    await invariants(page);
    await page.getByRole("dialog").getByRole("button", { name: "Done" }).click();
    await expect(page.locator("main")).not.toContainText("/join/");
  });

  test("Add person: an existing user from another group gets an ask-only invite; the email never breaks mid-word", async ({ page }) => {
    await go(page, "/group/members");
    await page.locator('[data-action="ga-add"]').click();
    await page.locator("#add-email").fill("sofia.brandt@northwind.dev");
    await page.locator('[data-action="ga-lookup"]').click();
    await expect(page.getByRole("dialog")).toContainText("Invite Sofia Brandt?");
    const lines = await page.locator(".kv dd").first().evaluate((e) => Math.round(e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight)));
    expect(lines).toBe(1);
    await page.locator('[data-action="ga-send-invite"]').click();
    await expect(page.locator("main")).toContainText("Priya Nair");
  });

  test("invite links: options follow the realm maximum; create, shown once, revoke (8.13)", async ({ page }) => {
    await go(page, "/group/members", { ...GA, maxDays: 1 });
    await page.locator('[data-action="ga-link-new"]').click();
    expect(await page.locator("#ln-days option").allTextContents()).toEqual(["1 hour", "1 day"]);
    expect(await page.locator("#ln-uses option").allTextContents()).toEqual(["1 person", "5 people", "10 people", "25 people", "50 people", "No limit"]);
    await page.locator('[data-action="ga-link-create"]').click();
    await expect(page.getByRole("dialog").locator("code")).toContainText("/join/");
    await page.getByRole("dialog").getByRole("button", { name: "Done" }).click();
    await page.locator('[data-action="ga-link-revoke"]').first().click();
    await expect(page.locator(".badge", { hasText: "Revoked" }).first()).toBeVisible();
    await noToast(page);
  });

  test("spare order: Try first, a strategy, the live preview, save without a notification (5.3, 6.14)", async ({ page }) => {
    await go(page, "/group/order");
    await expect(page.locator(".oe-preview")).toContainText("Claude Max 20x, owned by Ben Okafor, answers.");
    await page.locator("#go-s-expiring").evaluate((e: HTMLElement) => e.click());
    await expect(page.getByText("Not saved yet. The preview already uses it.")).toBeVisible();
    await page.locator('[data-change="goPin"]').selectOption("u-mei");
    await expect(page.locator(".oe-pins")).toContainText("Shares no account, so this changes nothing");
    await expect(page.locator(".oe-preview")).toContainText("Tried first but skipped: Mei (shares nothing)");
    await page.locator('[data-action="ga-order-save"]').click();
    await expect(page.getByText("Saved. Used for the next new conversation.")).toBeVisible();
    await noToast(page);
    await invariants(page);
  });

  test("spare order: custom builder keeps option buttons on one line; preview speaks plainly", async ({ page }) => {
    await go(page, "/group/order");
    await page.locator("#go-s-custom").evaluate((e: HTMLElement) => e.click());
    for (const b of await page.locator(".oe-custom .opts .segmented button").all()) expect((await b.boundingBox())!.height).toBeLessThan(44);
    await expect(page.locator("main")).not.toContainText(/\b429\b|keyconnect_/);
    await invariants(page);
  });

  test("spare order: the preview's note names no side (it sits below the order on a phone; 5.6)", async ({ page }) => {
    await go(page, "/group/order");
    await expect(page.locator("main")).toContainText("With the order you set, right now. Nothing is sent.");
    await expect(page.locator("main")).not.toContainText("on the left");
  });

  test("dropdowns have a search field: a person to try first is found by typing", async ({ page }) => {
    await go(page, "/group/order");
    await page.waitForLoadState("networkidle");
    await page.getByLabel("Person to try first").click();
    const list = page.locator("[data-slot=combobox-content]");
    await expect(list.getByRole("combobox")).toBeFocused();
    await list.getByRole("combobox").fill("mei");
    await expect(list.getByRole("option")).toHaveCount(1);
    await page.keyboard.press("Enter");
    await expect(page.locator(".oe-pins")).toContainText("Mei");
    await expect(list).toHaveCount(0);
  });

  test("spare order: one left edge, no text or button outside its panel, room under the choices", async ({ page }) => {
    await go(page, "/group/order");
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

  test("Desktop app: both download tables share columns; the commands are whole and start under the first column", async ({ page }) => {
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
      const box = document.querySelector("#server-downloads .copyable")!, note = document.querySelector("#server-downloads p")!;
      return { file: [col("all-downloads", "File"), col("server-downloads", "File")], size: [col("all-downloads", "Size"), col("server-downloads", "Size")],
        starts: [left(document.querySelector("#server-downloads .panel-sub")!), Math.round(box.getBoundingClientRect().left), left(note)],
        cut: [...document.querySelectorAll(".copyable code")].filter((c) => c.scrollWidth > c.clientWidth + 1).map((c) => c.textContent) };
    });
    expect(r.cut, "commands cut off").toEqual([]);
    expect(Math.max(...r.starts) - Math.min(...r.starts), `starts: ${r.starts}`).toBeLessThanOrEqual(1);
    if (isPhone(page)) return;
    expect(Math.abs(r.file[0] - r.file[1])).toBeLessThanOrEqual(1);
    expect(Math.abs(r.size[0] - r.size[1])).toBeLessThanOrEqual(1);
  });

  test("a resize (a phone's keyboard, a turned phone) keeps what was typed", async ({ page }) => {
    await go(page, "/group/members");
    await page.locator('[data-action="ga-add"]').click();
    await page.locator("#add-email").fill("new.person@northwind.dev");
    const { width, height } = page.viewportSize()!;
    await page.setViewportSize({ width: width - 40, height: height - 250 });
    await page.waitForTimeout(500);
    await expect(page.locator("#add-email")).toHaveValue("new.person@northwind.dev");
    await expect(page.locator("#add-email")).toBeFocused();
  });

  test("spare order: a 409 asks to reload", async ({ page }) => {
    await go(page, "/group/order", { ...GA, "PUT /api/web/group/settings": () => ({ status: 409, body: { error: { type: "keyconnect_conflict", message: "Changed by someone else, reload", code: 409 } } }) });
    await page.waitForLoadState("networkidle"); // a click in the first milliseconds is overwritten by the loaded order
    await page.locator("#go-s-expiring").evaluate((e: HTMLElement) => e.click());
    await page.locator('[data-action="ga-order-save"]').click();
    await expect(page.getByText("Someone else changed the order. Reload to see it, then make your change again.")).toBeVisible();
  });

  test("sharing: default limit is a short select that saves without a notification; one bounds note", async ({ page }) => {
    await go(page, "/group/sharing");
    expect(await page.locator("#def-limit").evaluate((e) => e.getBoundingClientRect().width)).toBeLessThan(200);
    await page.locator("#def-limit").selectOption("40");
    await expect(page.locator("#def-limit")).toHaveValue("40");
    await noToast(page);
    await expect(page.getByText("Your realm admin sets the bounds below.")).toHaveCount(1);
  });

  test("audit: words only, including what the page itself wrote", async ({ page }) => {
    await go(page, "/group/members");
    await page.locator('[data-action="ga-link-new"]').click();
    await page.locator('[data-action="ga-link-create"]').click();
    await page.getByRole("dialog").getByRole("button", { name: "Done" }).click();
    await nav(page, "Audit");
    const first = page.locator("tbody tr").first();
    await expect(first).toContainText("Invite link created");
    await expect(first).toContainText("up to 10 people");
    await expect(page.locator("main")).not.toContainText(/\bil-|\bheadroom\b|\bu-ana\b/);
    await expect(page.locator("main")).toContainText("Joined through invite link · Ana Kovacs's link of");
  });

  test("stacked rows label cells in plain words", async ({ page }) => {
    await go(page, "/group/members");
    for (const label of ["Members", "Sharing", "Audit"]) {
      await nav(page, label);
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
    for (const sel of ['[data-action="ga-remove"]', '[data-action="ga-withdraw"]', '[data-action="ga-link-revoke"]']) {
      expect((await page.locator(sel).first().boundingBox())!.height, sel).toBeGreaterThanOrEqual(44);
    }
    await page.locator('[data-action="ga-add"]').click();
    await page.locator("#add-email").fill("new.person@northwind.dev");
    await page.locator('[data-action="ga-lookup"]').click();
    await expect(page.getByRole("dialog").getByRole("button", { name: "Done" })).toBeVisible();
    const done = (await page.getByRole("dialog").getByRole("button", { name: "Done" }).boundingBox())!;
    expect(done.y + done.height).toBeLessThanOrEqual(page.viewportSize()!.height);
  });
});

test.describe("invitation card (5.5)", () => {
  const CARD = [{ id: "inv-9", group: { id: "g-design", name: "design" }, inviter: "Kenji Sato", home_group: "platform", expires_at: "2025-11-24T12:00:00Z" }];
  test("readable text, Join and No thanks side by side, then joined", async ({ page }) => {
    const mock = await go(page, "/metrics", { invitationCards: CARD });
    const card = page.getByRole("region", { name: "Invitation" });
    await expect(card).toContainText("Kenji Sato invites you to join design as an ask-only member.");
    const w = await card.locator(".grow").evaluate((e) => e.getBoundingClientRect().width);
    expect(w).toBeGreaterThan(Math.min(280, page.viewportSize()!.width - 80));
    for (const n of ["No thanks", "Join"]) expect((await card.getByRole("button", { name: n, exact: true }).boundingBox())!.height).toBeGreaterThanOrEqual(isPhone(page) ? 44 : 30);
    await invariants(page);
    await card.getByRole("button", { name: "Join", exact: true }).click();
    await expect(page.getByText("You joined design as an ask-only member")).toBeVisible();
    expect(mock.state.calls).toContain("POST /api/web/invites/inv-9/accept");
  });
});

test.describe("join page (8.1)", () => {
  const TOKEN = "q8Zt3VnR0mKa7xYc2LwP5eJh9sGd1BfU4oNiTyE6Hk";
  const JOIN = { token: TOKEN, info: { group: "design", kind: "link", inviter: "Kenji Sato", already_member: false, email_matches: null } };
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
  test("signed out: sign in or create an account; bad link: one message", async ({ page }) => {
    await go(page, `/join/${TOKEN}`, { join: JOIN, signedOut: true });
    await expect(page.getByRole("button", { name: "Sign in to join" })).toBeVisible();
    await invariants(page);
    await page.getByRole("button", { name: "I don't have an account" }).click();
    await expect(page.getByRole("button", { name: "Create an account" })).toBeVisible();
    await go(page, "/join/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx", { join: JOIN });
    await expect(page.getByText("This invite link is invalid or has expired")).toBeVisible();
    await invariants(page);
  });
});

// ------------------------------------------------------------------ group accounts (9.10, the approved mock's page)
test.describe("group accounts (9.10)", () => {
  const open = async (page: Page) => { await go(page, "/group/members"); await nav(page, "Group accounts"); await expect(page.locator("h1")).toHaveText("Group accounts"); };
  const dialog = (page: Page) => page.locator("#overlay-root .modal");

  test("list: needs sign-in first with Sign in again, Managed by, Disconnect red; invariants", async ({ page }) => {
    await open(page);
    const first = page.locator("tbody tr").first();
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
      await expect(page.locator("tbody .ga-actions .btn:visible")).toHaveCount(await page.locator("tbody tr").count() + 1);
      const r = await page.locator("tbody [data-row-menu]").evaluateAll((els) => els.map((e) => { const b = e.getBoundingClientRect(); return { x: Math.round(b.x), over: b.right - e.closest(".panel")!.getBoundingClientRect().right }; }));
      expect(new Set(r.map((b) => b.x)).size, `More x per row at ${width}`).toBe(1);
      expect(Math.max(...r.map((b) => b.over)), `inside the panel at ${width}`).toBeLessThanOrEqual(0);
      if (width <= 640) continue;
      const flush = await page.evaluate(() => { const th = [...document.querySelectorAll("th")].at(-1)!, g = document.createRange(); g.selectNodeContents(th); return g.getBoundingClientRect().right - document.querySelector("tbody [data-row-menu] svg")!.getBoundingClientRect().right; });
      expect(Math.abs(flush), "the dots end where the heading ends").toBeLessThanOrEqual(1);
      const [head, sel] = await page.evaluate(() => { const th = [...document.querySelectorAll("th")].find((t) => t.textContent!.includes("Others stop at"))!; const g = document.createRange(); g.selectNodeContents(th); return [g.getBoundingClientRect().left, document.querySelector("tbody .select-sm")!.getBoundingClientRect().left]; });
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

  test("the note under the table keeps the --space-4 spacing (review fix)", async ({ page }) => {
    await open(page);
    const gap = await page.locator("main p.faint").last().evaluate((p) => p.getBoundingClientRect().top - p.previousElementSibling!.getBoundingClientRect().bottom);
    const token = await page.evaluate(() => { const d = document.createElement("div"); d.style.height = "var(--space-4)"; document.body.append(d); const h = d.getBoundingClientRect().height; d.remove(); return h; });
    expect(Math.round(gap)).toBeGreaterThanOrEqual(Math.round(token));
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
    await expect(page.locator("tbody tr", { hasText: "Team Mistral key" }).locator("select")).toHaveValue("100");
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
    await expect(dialog(page)).toContainText("Paste the address you end up on");
    await expect(dialog(page).locator('a[target="_blank"]')).toHaveAttribute("rel", /noopener/);
    await invariants(page);
    await page.locator("#ga-url").fill("http://localhost:54545/callback?code=abc&state=xyz");
    await page.locator('[data-action="ga-acct-paste"]').click();
    await expect(dialog(page)).toContainText("is connected");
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
    await page.locator("#ga-url").fill("http://localhost:54545/callback?code=abc&state=xyz");
    await page.locator('[data-action="ga-acct-paste"]').click();
    await expect(dialog(page)).toContainText("Team Claude is signed in again");
    await dialog(page).getByRole("button", { name: "Done" }).click();
    const row = page.locator("tbody tr", { hasText: "Team OpenAI key" });
    const pick = async (r: typeof row, name: string) => { await r.locator("[data-row-menu]").click(); await page.getByRole("menuitem", { name }).click(); };
    await pick(row, "Pause");
    await expect(row).toContainText("Paused");
    await pick(row, "Rename");
    await page.locator("#ga-rename").fill("Team GPT");
    await page.locator('[data-action="ga-acct-rename-ok"]').click();
    const renamed = page.locator("tbody tr", { hasText: "Team GPT" });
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
    await expectPanelGaps(page, ["/group/members", "/group/order", "/group/sharing", "/group/audit"]
      .map((path) => [path, () => page.goto(path)] as [string, () => Promise<unknown>]));
  });
});
