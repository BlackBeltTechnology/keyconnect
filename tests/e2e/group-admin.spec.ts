// L3: the web client's group admin pages ("My group"), the invitation card and the join page, on the real pages with
// the shared mock API (group-admin.config.ts: Vite only, no stack). The same tasks and invariants as the approved
// mock's suite (admin-mock.spec.ts "group admin pages", "join page"): no overflow, aria booleans, axe WCAG 2.2 AA,
// red destructive actions, dialogs updating in place without notifications, plain words.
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
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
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
  test("group admin: My group · platform with four pages and the role Group admin", async ({ page }) => {
    await go(page, "/metrics");
    if (isPhone(page)) await page.locator('[data-action="toggle-nav"]').click();
    await expect(page.locator(".nav-section", { hasText: "My group · platform" })).toBeVisible();
    for (const l of ["Members", "Spare order", "Sharing", "Audit"]) await expect(page.locator("a.nav-link", { hasText: l })).toBeVisible();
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

  test("Add person: inline validation, steps in place, the personal link once (mail off)", async ({ page }) => {
    await go(page, "/group/members");
    await page.locator('[data-action="ga-add"]').click();
    await page.waitForTimeout(350);
    await page.locator('[data-action="ga-lookup"]').click();
    await expect(page.getByRole("dialog")).toContainText("Enter an email like");
    await page.locator("#add-email").fill("lea.roth@northwind.dev");
    await page.locator('[data-action="ga-lookup"]').click();
    await expect(page.getByRole("dialog")).toContainText("Invite lea.roth@northwind.dev to platform?");
    const running = await page.locator("#overlay-root .modal, #overlay-root .overlay").evaluateAll((els) => els.flatMap((d) => d.getAnimations().filter((a) => a.playState === "running")).length);
    expect(running, "dialog must not re-animate between steps").toBe(0);
    await page.locator('[data-action="ga-send-email"]').click();
    await expect(page.getByRole("dialog")).toContainText("Send this to lea.roth@northwind.dev. It works only for lea.roth@northwind.dev.");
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

  test("spare order: a 409 asks to reload", async ({ page }) => {
    await go(page, "/group/order", { ...GA, "PUT /api/web/group/settings": () => ({ status: 409, body: { error: { type: "keyconnect_conflict", message: "Changed by someone else, reload", code: 409 } } }) });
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
    await page.locator('[data-action="ga-send-email"]').click();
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
