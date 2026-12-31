// L3 on the built KeyConnect plugin (realm admins) with the fake plugin API (plugin-fake.ts), in desktop light/dark
// and phone: every page, the claim origin check, text-only rendering, first run in at most 4 clicks, Add people, the
// invite link maximum, Groups writes and the quiet-page rules (admin-plugin; tasks 6.3, 6.15, 8.4, 8.7, 8.8, 8.10,
// 8.12, 8.13). The stack L3 (plugin.spec.ts) drives the same pages through the real LiteLLM and keyconnect-api.
import { tablesAlign } from "./table-align";
import { expect, test, type Page } from "@playwright/test";
import { dialogs, expectDanger, expectHealthRows, expectPanelGaps, expectQuietDrawerEdit, expectSavebarClear, invariants, pluginNav, settled } from "./admin-invariants";
// @ts-expect-error a plain script: the scorer of the mocks
import { CHECKS } from "../../mockups/admin-surfaces/score/score-admin.cjs";
import { reviewIssueTests } from "./admin-quiet";
import { fakePlugin, openPlugin, ORIGIN, sharedLogin, story } from "./plugin-fake";

const isPhone = (page: Page) => (page.viewportSize()?.width ?? 1440) < 640;
const nav = pluginNav;

test.describe("plugin shell", () => {
  test("every page opens from the nav and passes the invariants", async ({ page }) => {
    test.slow();
    await fakePlugin(page);
    await openPlugin(page);
    // the menu: no section headings, Keys are on People and Requests on Health
    if (isPhone(page)) await page.getByRole("button", { name: "Open menu" }).click();
    await expect(page.locator("[data-sidebar=sidebar] [data-action=tab]")).toHaveText([/Groups/, /People/, /Accounts/, /Models/, /Health/, /Audit log/]);
    await expect(page.locator("[data-sidebar=group-label]")).toHaveCount(0);
    if (isPhone(page)) { await page.keyboard.press("Escape"); await expect(page.locator("[data-slot=sidebar][data-mobile]")).toHaveCount(0); }
    for (const [tab, h1] of [["groups", "Groups"], ["models", "Models"], ["pool", "Accounts"], ["people", "People"], ["health", "Health"], ["audit", "Audit log"]]) {
      await nav(page, tab);
      await expect(page.locator("h1")).toHaveText(h1);
      const menu = page.getByRole("button", { name: "Open menu" });
      if (await menu.isVisible()) await menu.click();
      await expect(page.locator(`[data-sidebar=sidebar] [data-value="${tab}"]`)).toHaveAttribute("aria-current", "page");
      if (await menu.count() && isPhone(page)) { await invariants(page); await page.keyboard.press("Escape"); await expect(page.locator("[data-slot=sidebar][data-mobile]")).toHaveCount(0); }
      await invariants(page);
    }
    const usage = page.locator("a[data-usage]");
    await expect(usage).toHaveAttribute("href", "https://keyconnect.northwind.test/metrics?scope=all");
    await expect(usage).toHaveAttribute("target", "_blank");
  });

  test("the old addresses #keys and #requests open the page that holds them now", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page, "keys");
    await expect(page.locator("h1")).toHaveText("People");
    await expect(page.locator('.table-wrap[aria-label="Keys"]')).toBeVisible();
    await openPlugin(page, "health");
    await page.evaluate(() => { location.hash = "keys"; });
    await expect(page.locator("h1")).toHaveText("People");
    await page.evaluate(() => { location.hash = "requests"; });
    await expect(page.locator("h1")).toHaveText("Health");
    await expect(page.getByRole("heading", { name: "Requests in the last 7 days" })).toBeVisible();
  });

  test("Revoke on API keys still works while a filter is on, and the filter stays", async ({ page }) => {
    const s = await fakePlugin(page);
    await openPlugin(page, "people");
    const keys = page.locator('[data-slot="data-table"]', { has: page.locator('[aria-label="Keys"]') });
    if (isPhone(page)) await keys.getByRole("button", { name: "Filter", exact: true }).click();
    else await keys.getByRole("button", { name: "Filter by Owner" }).click();
    await page.getByLabel("Owner contains").fill("sofia");
    await page.keyboard.press("Escape");
    await expect(keys).toContainText("1 of 2 shown");
    await keys.locator('[data-action="keyRevoke"]').click();
    await dialogs(page).getByRole("button", { name: "Revoke key" }).click();
    await expect(dialogs(page)).toHaveCount(0);
    expect(s.keys.find((k: any) => k.id === "k-2")!.status).toBe("revoked");
    await expect(keys).toContainText("0 of 1 shown");
    await expect(keys.getByRole("button", { name: "Clear filters" })).toBeVisible();
  });

  // The shell always fills what shows of its window: after every resize, and inside LiteLLM's frame, which is taller than
  // what shows while a banner is up.
  const SIZES = [[1568, 525], [1568, 870], [700, 400], [1200, 1000], [1440, 600], [1568, 870]];
  test("the page fills the window after every resize", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page, "pool");
    await expect(page.locator("h1")).toHaveText("Accounts");
    for (const [width, height] of SIZES) {
      await page.setViewportSize({ width, height });
      await expect.poll(() => page.locator(".pl-shell").boundingBox(), { message: `${width}x${height}`, timeout: 2000 }).toEqual({ x: 0, y: 0, width, height });
    }
  });

  test("inside a frame cut off by a banner the page fills what shows, after resizes and when the banner closes", async ({ page }) => {
    await fakePlugin(page);
    await page.route(`${ORIGIN}/host`, (r) => r.fulfill({ contentType: "text/html", body: `<!doctype html><meta name="viewport" content="width=device-width"><style>body{margin:0;height:100vh;overflow:hidden}#b{height:80px}iframe{border:0;display:block;width:100%;height:100vh}</style><div id="b"></div><iframe src="/kc-plugin/" title="x"></iframe>` }));
    await page.goto(`${ORIGIN}/host`);
    const shell = page.frameLocator("iframe").locator(".pl-shell");
    const height = () => shell.evaluate((e) => Math.round(e.getBoundingClientRect().height));
    for (const [width, h] of SIZES) {
      await page.setViewportSize({ width, height: h });
      await expect.poll(height, { message: `${width}x${h}`, timeout: 2000 }).toBe(h - 80);
    }
    await page.evaluate(() => document.getElementById("b")!.remove());
    await expect.poll(height, { message: "banner closed", timeout: 2000 }).toBe(870);
  });

  test("values from the server render as text, never as markup", async ({ page }) => {
    let dialog = false;
    page.on("dialog", (d) => { dialog = true; void d.dismiss(); });
    await fakePlugin(page);
    await openPlugin(page, "pool");
    await page.getByRole("button", { name: "Expand all" }).click();
    await expect(page.getByText("<img src=x onerror=alert(1)>").first()).toBeVisible();
    expect(await page.locator("img[src='x']").count()).toBe(0);
    expect(dialog).toBe(false);
  });
});

test.describe("claim from LiteLLM", () => {
  test("accepted from the parent on the same origin, signed-in admin at the sidebar foot", async ({ page }) => {
    const s = await fakePlugin(page);
    await page.goto(`${ORIGIN}/frame.html`);
    const frame = page.frameLocator("#f");
    await expect(frame.locator(".pl-ident")).toContainText("Signed in through LiteLLM as Ben Okafor");
    expect(s.authCalls).toBe(1);
  });

  test("ignored from a page on another origin", async ({ page, context }) => {
    const s = await fakePlugin(page);
    const EVIL = "https://elsewhere.example.com";
    await context.route(`${EVIL}/**`, (r) => r.fulfill({ status: 200, contentType: "text/html", body: `<!doctype html><iframe id="f" width="1200" height="600" src="${ORIGIN}/kc-plugin/" title="x"></iframe><script>document.getElementById("f").addEventListener("load", e => e.target.contentWindow.postMessage({type: "litellm-auth", session_claim: "stolen"}, "*"));</script>` }));
    await page.goto(`${EVIL}/x.html`);
    await expect(page.frameLocator("#f").locator(".pl-ident")).toContainText("waiting for LiteLLM");
    await page.waitForTimeout(500);
    expect(s.authCalls).toBe(0);
  });
});

test.describe("first run and adding people", () => {
  /** The title keeps the card's own padding above it, as at its sides. */
  const roomAbove = async (page: Page) => expect(await page.evaluate(() => { const h = document.querySelector("h1")!.getBoundingClientRect(), c = document.querySelector(".first-run .panel")!.getBoundingClientRect(); return Math.round(h.top - c.top) - Math.round(h.left - c.left); })).toBeGreaterThanOrEqual(0);
  test("a server set up from a file: the first admin chooses a group, then is on People", async ({ page }) => {
    const s = story();
    s.people = s.people.filter((p: any) => p.id === "u-ben");
    s.people[0].home = null;
    await fakePlugin(page, s);
    await openPlugin(page);
    await expect(page.locator("h1")).toHaveText("Welcome to KeyConnect");
    await roomAbove(page);
    await invariants(page);
    await page.getByLabel("Your group").selectOption("design");
    await page.getByRole("button", { name: "Join group" }).click();
    await expect(page.locator("h1")).toHaveText("People");
    await expect(page.locator('[data-action="addOpen"]')).toBeFocused();
    await expect(page.locator("tbody tr").first()).toContainText("Ben Okafor");
    await expect(page.locator("tbody tr").first()).toContainText("design");
  });

  test("a fresh install: group and first person in at most 4 clicks, password shown once with Copy", async ({ page }) => {
    const s = await fakePlugin(page, story({ empty: true }));
    await openPlugin(page);
    await expect(page.locator("h1")).toHaveText("Welcome to KeyConnect");
    await roomAbove(page);
    let clicks = 0;
    const click = async (loc: ReturnType<Page["locator"]>) => { clicks++; await loc.click(); };
    await page.locator("#fr-name").fill("team");
    await click(page.getByRole("button", { name: "Create group" }));
    await expect(page.locator("h1")).toHaveText("People");
    await expect(page.locator('[data-action="addOpen"]')).toBeFocused();
    await expect(page.locator(".toast, [data-slot=toast]")).toHaveCount(0);
    await click(page.locator('[data-action="addOpen"]'));
    await page.locator("#ad-name").fill("Nina Berg");
    await page.locator("#ad-email").fill("nina.berg@northwind.dev");
    await click(page.getByRole("button", { name: "Add person" }));
    await expect(dialogs(page)).toContainText("Nina Berg was added to team");
    await expect(page.locator(".secret")).toHaveText("Tq7mZr4KxPa2Wn9e");
    await expect(dialogs(page).getByRole("button", { name: "Copy" })).toBeVisible();
    expect(clicks).toBeLessThanOrEqual(4);
    expect(s.calls.map((c) => `${c.method} ${c.path}`)).toEqual(["POST /groups", "POST /people"]);
    expect(s.calls[0].body).toEqual({ name: "team", make_home: true });
    await invariants(page);
  });

  test("invite link instead, its lifetime cut at the realm maximum", async ({ page }) => {
    const s = await fakePlugin(page);
    await openPlugin(page, "people");
    await page.locator('[data-action="addOpen"]').click();
    await page.getByText("Invite link", { exact: true }).click();
    await expect(page.locator("#ad-days option")).toHaveText(["1 hour", "1 day", "7 days"]);
    await page.locator("#ad-uses").selectOption("50");
    await page.getByRole("button", { name: "Create link" }).click();
    await expect(page.locator(".secret")).toContainText("/join/");
    expect(s.calls.at(-1)).toEqual({ method: "POST", path: "/groups/g-platform/links", body: { lifetime: "7d", max_uses: 50 } });
  });

  test("an email already in KeyConnect is refused in the dialog", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page, "people");
    await page.locator('[data-action="addOpen"]').click();
    await page.locator("#ad-name").fill("Bob");
    await page.locator("#ad-email").fill("bob.lindqvist@northwind.dev");
    await page.getByRole("button", { name: "Add person" }).click();
    await expect(dialogs(page)).toContainText("Someone with this email is already in KeyConnect.");
  });
});

test.describe("Groups", () => {
  test("invite link maximum saves at once and changes the Expires after choices", async ({ page }) => {
    const s = await fakePlugin(page);
    await openPlugin(page);
    await page.locator("#r-linkmax").selectOption("1");
    await expect.poll(() => s.maxDays).toBe(1);
    await expect(page.locator(".savebar")).toHaveCount(0);
    await nav(page, "people");
    await page.locator('[data-action="addOpen"]').click();
    await page.getByText("Invite link", { exact: true }).click();
    await expect(page.locator("#ad-days option")).toHaveText(["1 hour", "1 day"]);
  });

  test("tabs, '+' creates a group, duplicates are refused", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page);
    const tabs = page.getByRole("tablist", { name: "Groups" }).getByRole("tab");
    await expect(tabs).toHaveText(["platform", "design", "data"]);
    await page.locator("[data-grp-add]").click();
    await page.locator("#grp-name").fill("data");
    await page.getByRole("button", { name: "Create group" }).click();
    await expect(dialogs(page)).toContainText("A group named data already exists.");
    await page.locator("#grp-name").fill("research");
    await page.getByRole("button", { name: "Create group" }).click();
    await expect(tabs).toHaveText(["platform", "design", "data", "research"]);
    await expect(tabs.nth(3)).toHaveAttribute("aria-selected", "true");
  });

  test("lowering the highest share lists the clamp before saving", async ({ page }) => {
    const s = await fakePlugin(page);
    await openPlugin(page);
    await page.locator("#r-highestLimit").selectOption("60");
    await expect(page.locator(".savebar")).toBeVisible();
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(dialogs(page)).toContainText("Johnny Reyes's Claude Max limit 70% to 60%");
    await page.getByRole("button", { name: "Save and clamp" }).click();
    await expect(page.locator(".savebar")).toHaveCount(0);
    expect(s.calls.at(-1)!.path).toBe("/groups/g-platform/rules");
  });

  test("the Unsaved changes bar never hides the content under it (375/768/1440)", async ({ page }) => {
    await fakePlugin(page);
    await expectSavebarClear(page, () => openPlugin(page), async () => {
      await page.locator('[data-action="grpMore"]').click();
      await page.locator(".chips .chip-toggle").last().click();
    }, ".chips", "#r-linkmax");
  });

  test("spare tokens switch: on by default, turning it off confirms that queues end with them (9.2)", async ({ page }) => {
    const s = await fakePlugin(page);
    await openPlugin(page);
    await expect(page.locator("#r-spareMovable")).toHaveCount(0); // under More rules
    await page.locator('[data-action="grpMore"]').click();
    const sw = page.getByRole("switch", { name: "Members may use shared tokens before their own" });
    await expect(sw).toBeChecked();
    await sw.uncheck();
    await expect(page.getByRole("region", { name: "Unsaved changes" })).toBeVisible();
    await page.getByRole("button", { name: "Save", exact: true }).click();
    const dialog = dialogs(page);
    await expect(dialog).toContainText("Every member of platform gets the group's spare tokens back at the end of their queue.");
    await invariants(page);
    await dialog.locator('[data-action="commitRules"]').click();
    await expect(page.getByRole("region", { name: "Unsaved changes" })).toHaveCount(0);
    await expect(sw).not.toBeChecked();
    expect(s.calls.at(-1)).toMatchObject({ path: "/groups/g-platform/rules", body: { rules: { spareMovable: false } } });
    // turning it on again needs no confirmation
    await sw.check();
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(dialogs(page)).toHaveCount(0);
    await expect(page.getByRole("region", { name: "Unsaved changes" })).toHaveCount(0);
    await expect(sw).toBeChecked();
    expect(s.calls.at(-1)).toMatchObject({ path: "/groups/g-platform/rules", body: { rules: { spareMovable: true } } });
  });

  test("Members, Sharing limits and Invite links; the rest behind More rules", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page);
    await expect(page.locator(".grp-page .set-title")).toHaveText(["Members", "Sharing limits", "Invite links"]);
    await expect(page.getByLabel("Share of one account")).toBeVisible();
    await expect(page.getByLabel("One gift")).toBeVisible();
    await expect(page.locator(".chips")).toHaveCount(0);
    const more = page.locator('[data-action="grpMore"]');
    await expect(more).toHaveAttribute("aria-expanded", "false");
    await more.click();
    await expect(more).toHaveAttribute("aria-expanded", "true");
    await expect(page.locator(".chips")).toBeVisible();
  });

  test("More rules opens by itself when a sorting option in use is unticked", async ({ page }) => {
    const s = story();
    s.groups[0].rules.sortKeys = s.groups[0].rules.sortKeys.filter((k: string) => k !== "reset"); // the order in use starts with it
    await fakePlugin(page, s);
    await openPlugin(page);
    const more = page.locator('[data-action="grpMore"]');
    await expect(more).toHaveAttribute("aria-expanded", "true");
    await expect(page.locator("#sk-reset")).not.toBeChecked();
    await expect(page.locator(".grp-page")).toContainText("Can't save");
    await more.click(); // it cannot be closed while the order can't be saved
    await expect(more).toHaveAttribute("aria-expanded", "true");
    await invariants(page);
  });

  test("Delete group is a red, borderless row action", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page);
    await page.getByRole("tab", { name: "design" }).click();
    await expectDanger(page, '[data-action="grpDelete"]');
  });
});

test.describe("People drawer", () => {
  test("adding an ask-only group edits in place: no re-animation, no notification", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page, "people");
    await page.locator('tr:has([data-id="u-ana"]) td').nth(1).click(); // a click anywhere on the row opens it
    await expect(page.locator(".drawer")).toBeVisible();
    await page.waitForTimeout(350);
    await page.getByRole("button", { name: "Add group" }).click();
    await page.getByRole("menuitem", { name: "design" }).click();
    await expect(page.locator('.drawer [data-tagset="ask"] .tag')).toContainText("design");
    await expectQuietDrawerEdit(page);
    await expectDanger(page, '.drawer [data-action="pdSuspend"]');
    await invariants(page);
  });

  // Roles use the same tag row as "Can also ask in" (admin-plugin "Roles and ask-only groups as tag rows").
  const openAna = async (page: Page, id = "u-ana") => {
    await fakePlugin(page);
    await openPlugin(page, "people");
    await page.locator(`tr:has([data-id="${id}"]) td`).nth(1).click();
    await expect(page.locator(".drawer")).toBeVisible();
    await page.waitForTimeout(350);
  };

  test("roles: tags with '-' and '+', realm admin covers group admin", async ({ page }) => {
    await openAna(page);
    const tags = page.locator('[data-tagset="role"] .tag');
    await expect(page.locator('.drawer .pd-rows input[type="checkbox"]')).toHaveCount(0);
    await expect(tags).toHaveText(["Group admin of platform"]);
    await page.getByRole("button", { name: "Add role" }).click();
    const menu = page.getByRole("menu", { name: "Roles to give" });
    await expect(menu.getByRole("menuitem")).toHaveText(["Realm admin"]);
    await menu.getByRole("menuitem", { name: "Realm admin" }).click();
    await expectQuietDrawerEdit(page);
    await expect(tags).toHaveText(["Realm admin"]);
    await expect(page.getByRole("button", { name: "Add role" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Remove Realm admin" })).toBeFocused();

    await page.getByRole("button", { name: "Remove Realm admin" }).click();
    await expectQuietDrawerEdit(page);
    await expect(tags).toHaveCount(0);
    await expect(page.locator('[data-tagset="role"]')).toContainText("Member");
    await page.getByRole("button", { name: "Add role" }).click();
    await expect(page.getByRole("menu", { name: "Roles to give" }).getByRole("menuitem")).toHaveText(["Realm admin", "Group admin of platform"]);
    await page.getByRole("menuitem", { name: "Group admin of platform" }).click();
    await expect(tags).toHaveText(["Group admin of platform"]);
    await invariants(page);
  });

  test("roles: keyboard menu, Escape closes it before the drawer, 44px targets on phones", async ({ page }) => {
    await openAna(page, "u-bob");
    const plus = page.getByRole("button", { name: "Add role" });
    await plus.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("menuitem").first()).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await expect(page.getByRole("menuitem", { name: "Group admin of platform" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("menu")).toHaveCount(0);
    await expect(page.locator(".drawer")).toBeVisible();
    await expect(plus).toBeFocused();
    await expect(plus).toHaveAttribute("aria-expanded", "false");
    if (isPhone(page)) {
      for (const b of await page.locator(".tagset button").all()) {
        const box = (await b.boundingBox())!;
        expect(Math.min(box.width, box.height), "tag buttons are 44px on phones").toBeGreaterThanOrEqual(44);
      }
    }
  });

  test("roles: the last realm admin cannot be removed", async ({ page }) => {
    await openAna(page, "u-ben");
    await page.getByRole("button", { name: "Remove Realm admin" }).click();
    await expect(page.locator(".drawer").getByText("Appoint another realm admin first.")).toBeVisible();
    await expect(page.locator('[data-tagset="role"] .tag')).toHaveText(["Realm admin"]);
    await expectQuietDrawerEdit(page);
    await invariants(page);
  });

  test("a realm admin's sign-in is reset on the server: no temporary password, no Remove passkeys", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page, "people");
    await page.locator('[data-action="personOpen"][data-id="u-ben"]').click();
    await expect(page.locator(".drawer")).toContainText("Home group");
    await expect(page.getByRole("button", { name: "Set a temporary password" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Remove passkeys" })).toHaveCount(0);
  });

  test("lost device: Remove passkeys asks first, then says so in the drawer", async ({ page }) => {
    const s = await fakePlugin(page);
    await openPlugin(page, "people");
    await page.locator('[data-action="personOpen"][data-id="u-ana"]').click();
    await page.getByRole("button", { name: "Remove passkeys" }).click();
    await expect(page.locator(".modal")).toContainText("signed out in every browser and desktop app");
    expect(s.calls.some((c: any) => c.path.endsWith("/remove-passkeys"))).toBe(false);
    await page.locator(".modal").getByRole("button", { name: "Remove passkeys" }).click();
    await expect(page.locator(".drawer")).toContainText("Passkeys removed.");
    expect(s.calls.some((c: any) => c.method === "POST" && c.path === "/people/u-ana/remove-passkeys")).toBe(true);
  });
});

test.describe("Accounts, Health, Models", () => {
  test("provider panels start collapsed, Expand all opens them, pausing a provider confirms first", async ({ page }) => {
    const s = await fakePlugin(page);
    await openPlugin(page, "pool");
    await expect(page.locator("[data-slot=provider-toggle][aria-expanded='true']")).toHaveCount(0);
    await page.getByRole("button", { name: "Expand all" }).click();
    await expect(page.locator("[data-slot=provider-toggle][aria-expanded='false']")).toHaveCount(0);
    await page.getByRole("button", { name: "Pause Claude" }).click();
    await dialogs(page).getByRole("button", { name: "Pause Claude" }).click();
    await expect(page.getByRole("button", { name: "Resume Claude" })).toBeVisible();
    expect(s.calls.at(-1)!.path).toBe("/providers/anthropic/pause");
  });

  test("a group account names its group and manager, pauses and disconnects, and has no add button (9.10)", async ({ page }) => {
    const s = await fakePlugin(page);
    await openPlugin(page, "pool");
    await page.getByRole("button", { name: "Expand all" }).click();
    const row = page.getByRole("button", { name: /^Team Claude/ });
    await expect(row.locator("small")).toHaveText("Group account · platform · managed by Ana Kovacs");
    const [cell, status] = await Promise.all([row.boundingBox(), page.locator("tr", { has: row }).locator("td").nth(1).boundingBox()]);
    if (!isPhone(page)) expect(cell!.x + cell!.width).toBeLessThanOrEqual(status!.x); // the long line wraps, never under Status
    await expect(page.getByRole("button", { name: /^Company DeepSeek key/ }).locator("small")).toContainText("Shared with all groups");
    await expect(page.locator("main [data-row-main] small", { hasText: "Shared with all groups" })).toHaveCount(1);
    await expect(page.locator(".page-head button")).toHaveText(["Add shared provider"]); // connecting one: the web client
    await expect(page.getByRole("button", { name: /^(add|connect)\b.*group account/i })).toHaveCount(0);
    await row.click();
    const drawer = dialogs(page);
    await expect(drawer).toContainText("Group account · platform · managed by Ana Kovacs");
    await expect(drawer).toContainText("platform's spare tokens only");
    await expect(drawer).toContainText("48%");
    await expect(drawer).not.toContainText("Usage not read yet");
    await expect(drawer).not.toContainText("Shared with all groups");
    await drawer.getByRole("button", { name: "Pause for everyone" }).click();
    await expect(dialogs(page)).toContainText("platform's group account Team Claude");
    await dialogs(page).getByRole("button", { name: "Pause account" }).click();
    await expect.poll(() => s.calls.at(-1)?.path).toBe("/accounts/a-team-claude/pause");
    await row.click();
    await dialogs(page).getByRole("button", { name: "Resume" }).click();
    await expect.poll(() => s.calls.at(-1)?.path).toBe("/accounts/a-team-claude/resume");
    await row.click();
    await expectDanger(page, '[data-slot="sheet"] [data-variant="ghost-danger"]');
    await dialogs(page).getByRole("button", { name: "Disconnect" }).click();
    await dialogs(page).getByRole("button", { name: "Disconnect" }).click();
    await expect.poll(() => s.calls.at(-1)).toMatchObject({ method: "DELETE", path: "/accounts/a-team-claude" });
    await expect(row).toHaveCount(0);
    await invariants(page);
  });

  test("Health shows issues first and open, codes and correlation ids only", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page, "health");
    const first = page.locator(".checks").first().locator("details.check").first();
    await expect(first).toHaveAttribute("open", "");
    await expect(first).toContainText("Redis");
    await expect(first).toContainText("unreachable");
    await expect(first).toContainText("c0ffee12");
    await expect(page.locator(".checks-ok")).not.toHaveAttribute("open", "");
    await expectHealthRows(page);
    await page.locator(".checks-ok > summary").click();
    await expectHealthRows(page);
    await invariants(page);
  });

  test("stacked panels and notes keep the gap tokens on every page, 375/768/1440, light and dark", async ({ page }) => {
    test.skip(test.info().project.name !== "desktop-light", "sweeps every width and theme itself");
    test.setTimeout(240_000);
    await fakePlugin(page);
    const tabs = ["groups", "models", "pool", "people", "health", "audit"];
    await expectPanelGaps(page, [
      ...tabs.map((t) => [t, () => openPlugin(page, t)] as [string, () => Promise<unknown>]),
      ["pool expanded", async () => { await openPlugin(page, "pool"); await page.getByRole("button", { name: "Expand all" }).click(); }],
      ["health all open", async () => { await openPlugin(page, "health"); await page.locator(".checks-ok > summary").click(); }],
    ]);
  });

  test("the audit log lists refused attempts", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page, "audit");
    await expect(page.locator("table")).toContainText("Refused");
    await expect(page.locator("table")).toContainText("Sharing rules changed");
    if (!isPhone(page)) await expect(page.locator("table")).toContainText("via web (group admin)");
  });
});

// ------------------------------------------------------------------------------------- Accounts: shared providers (D30, task 8.23)
// The approved mock's checks (admin-mock.spec.ts "shared provider", "shared provider caps") on the built page.
test.describe("Shared providers (D30)", () => {
  const add = async (page: Page, provider?: string, s = story()) => {
    await fakePlugin(page, s);
    await openPlugin(page, "pool");
    await page.getByRole("button", { name: "Add shared provider" }).click();
    const dialog = dialogs(page);
    if (provider) await dialog.getByRole("button", { name: provider, exact: true }).click();
    return { s, dialog };
  };
  const signedOut = (n: number) => { const s = story(), kinds = ["chatgpt", "anthropic", "gemini"];
    for (let i = 0; i < n; i++) s.accounts.push(sharedLogin(`a-out-${i}`, i ? `Team ${i} plan` : "Company ChatGPT", kinds[i % 3], true)); return s; };
  const choose = async (page: Page, label: string, option: string) => {
    await page.getByRole("combobox", { name: label }).click();
    await page.getByRole("option", { name: option, exact: true }).click();
  };
  const expandAll = (page: Page) => page.getByRole("button", { name: "Expand all" }).click();

  test("the picker: search, sign-ins and API keys, the whole catalogue, nothing found", async ({ page }) => {
    const { dialog } = await add(page);
    await expect(page.locator("#sp-q")).toBeFocused();
    const tiles = (group: string) => dialog.getByRole("region", { name: group }).getByRole("button", { name: /^(?!Show all)/ });
    await expect(tiles("Sign in with an account")).toHaveCount(5);
    await expect(tiles("Use an API key")).toHaveCount(14); // 13 most used + Other
    await invariants(page);
    await dialog.getByRole("button", { name: /^Show all \d+$/ }).click();
    expect(await tiles("Use an API key").count()).toBeGreaterThan(80);
    await expect(dialog).toContainText("Provider 12"); // never the raw id provider_12
    await page.locator("#sp-q").fill("claude");
    await expect(tiles("Sign in with an account")).toHaveCount(1);
    await expect(dialog.getByRole("status")).toHaveText("1 provider matches");
    await page.locator("#sp-q").fill("provider 1");
    await expect(dialog.getByRole("status")).toHaveText(/^\d+ providers match$/);
    await page.locator("#sp-q").fill("no such provider");
    await expect(dialog).toContainText('No provider matches "no such provider".');
    await dialog.getByRole("button", { name: "Other (OpenAI-compatible)" }).click();
    await expect(dialog.getByLabel("API Base")).toBeVisible();
    await invariants(page);
    await dialog.getByRole("button", { name: "Change" }).click(); // back, the search is kept
    await expect(page.locator("#sp-q")).toHaveValue("no such provider");
  });

  test("a key: a refused one stays in the dialog, a duplicate name says so, then listed; the key is never kept", async ({ page }) => {
    const { s, dialog } = await add(page, "DeepSeek");
    await expect(page.locator("#sp-name")).toHaveAttribute("placeholder", "Company DeepSeek key");
    await expect(page.locator("#sp-name")).toHaveAttribute("maxlength", "40");
    await invariants(page);
    await page.locator("#sp-api_key").fill("not-a-key");
    await dialog.getByRole("button", { name: "Check and add" }).click();
    await expect(dialog).toContainText("This doesn't look like a key for this provider.");
    await page.locator("#sp-name").fill("company deepseek KEY");
    await page.locator("#sp-api_key").fill("sk-company-91ab");
    await dialog.getByRole("button", { name: "Check and add" }).click();
    await expect(dialog).toContainText("You already have an account named 'Company DeepSeek key'.");
    await expect(page.locator("#sp-name")).toHaveValue("company deepseek KEY");
    await invariants(page);
    await page.locator("#sp-name").fill("");
    await choose(page, "Each group may use", "Up to half each");
    await dialog.getByRole("button", { name: "Check and add" }).click();
    await expect(dialog).toHaveCount(0);
    expect(s.calls.at(-1)).toEqual({ method: "POST", path: "/accounts/shared", body: { provider: "deepseek", label: null, api_key: "sk-company-91ab", fields: {}, weekly_budget_usd: 200, group_cap_pct: 50, terms_confirmed: true } });
    expect(JSON.stringify(await page.evaluate(() => ({ ...localStorage, ...sessionStorage })))).not.toContain("sk-company");
    await expandAll(page);
    await page.getByRole("button", { name: /^DeepSeek \(shared\)/ }).click();
    const drawer = dialogs(page);
    await expect(drawer).toContainText("shared with all groups");
    await expect(drawer).toContainText("ends 91ab, stored encrypted");
    await expect(page.locator("#cap-platform")).toHaveValue("50");
    await expect(page.locator("body")).not.toContainText("sk-company");
    await invariants(page);
  });

  test("a provider with many fields shows the needed ones, the rest behind More fields", async ({ page }) => {
    const { s, dialog } = await add(page, "Azure");
    await expect(dialog.getByLabel("API Base")).toHaveAttribute("placeholder", "https://...");
    await expect(dialog.getByLabel("Tenant ID")).toHaveCount(0);
    await dialog.getByRole("button", { name: "More fields" }).click();
    await dialog.getByLabel("Tenant ID").fill("t-1");
    await dialog.getByLabel("API Base").fill("https://company.openai.azure.com");
    await dialog.getByLabel("Azure API Key").fill("sk-azure-91ab");
    await invariants(page);
    await dialog.getByRole("button", { name: "Check and add" }).click();
    await expect(dialog).toHaveCount(0);
    expect(s.calls.at(-1)!.body).toMatchObject({ provider: "azure", api_key: "sk-azure-91ab", fields: { api_base: "https://company.openai.azure.com", tenant_id: "t-1" } });
  });

  test("a sign-in through the desktop app: the page waits and closes by itself (D32)", async ({ page }) => {
    const { s, dialog } = await add(page, "Claude");
    await dialog.getByRole("button", { name: "Sign in to Claude" }).click();
    const link = dialog.getByRole("link", { name: "Continue with Claude" });
    await expect(link).toHaveAttribute("href", "keyconnect://signin?server=https%3A%2F%2Fkc.example.com&login=login-1");
    await expect(link).toHaveAttribute("target", "_top"); // LiteLLM's page around the frame may refuse app links in frames
    await expect(dialog.getByRole("button", { name: "Paste the address instead" })).toBeVisible();
    await invariants(page);
    await link.evaluate((a) => a.addEventListener("click", (e) => e.preventDefault())); // no app on the test computer
    await link.click();
    await expect(dialog).toContainText("Finish in your browser");
    await expect(dialog.getByRole("button", { name: "Paste the address instead" })).toBeVisible();
    await invariants(page);
    s.appFinishes = true;
    await expect(dialog).toHaveCount(0, { timeout: 5000 });
    await expandAll(page);
    await expect(page.getByRole("button", { name: /^Claude \(shared\)/ })).toBeVisible();
  });

  test("a sign-in: terms warning, paste the address, listed with who manages it", async ({ page }) => {
    const { s, dialog } = await add(page, "Claude");
    await expect(dialog).toContainText("Check Claude's terms first");
    await expect(dialog.locator("input[type=password], #sp-budget")).toHaveCount(0);
    await page.locator("#sp-name").fill("Company Claude");
    await invariants(page);
    await dialog.getByRole("button", { name: "Sign in to Claude" }).click();
    await dialog.getByRole("button", { name: "Paste the address instead" }).click();
    const link = dialog.getByRole("link", { name: "Open Claude" });
    await expect(link).toHaveAttribute("href", "https://claude.ai/oauth/authorize?state=x");
    await expect(link).toHaveAttribute("rel", /noopener/);
    await invariants(page);
    await dialog.getByRole("button", { name: "Connect" }).click();
    await expect(dialog).toContainText("Paste the address first.");
    await page.locator("#signin-url").fill("http://localhost/callback");
    await dialog.getByRole("button", { name: "Connect" }).click();
    await expect(dialog).toContainText("This redirect does not belong to this sign-in.");
    await page.locator("#signin-url").fill("http://localhost/callback?code=x");
    await dialog.getByRole("button", { name: "Connect" }).click();
    await expect(dialog).toHaveCount(0);
    expect(s.calls[0]).toEqual({ method: "POST", path: "/accounts/shared/logins", body: { provider: "anthropic", label: "Company Claude", group_cap_pct: null, terms_confirmed: true } });
    await expandAll(page);
    await expect(page.getByRole("button", { name: /^Company Claude/ })).toContainText("Shared with all groups · managed by Ben Okafor");
  });

  test("closing an open sign-in cancels it on the server", async ({ page }) => {
    const { s, dialog } = await add(page, "Claude");
    await dialog.getByRole("button", { name: "Sign in to Claude" }).click();
    await expect(dialog.getByRole("link", { name: "Continue with Claude" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect.poll(() => s.calls.at(-1)).toMatchObject({ method: "DELETE", path: "/accounts/shared/logins/login-1" });
  });

  const signedOutToast = (page: Page) => page.locator("[data-slot=toast]", { hasText: "signed out" });

  test("the notification floats: it takes no space on the page and lies over everything, dialogs too", async ({ page }) => {
    const layout = async (out: number) => {
      await page.goto("about:blank");
      await page.unrouteAll({ behavior: "wait" });
      await fakePlugin(page, signedOut(out));
      await openPlugin(page, "groups");
      await expect(page.locator("h1")).toHaveText("Groups");
      await expect(signedOutToast(page)).toHaveCount(out ? 1 : 0);
      return page.locator("#main").evaluate((m) => ({ box: JSON.stringify(m.getBoundingClientRect()), height: m.scrollHeight }));
    };
    const without = await layout(0);
    for (const n of [1, 10]) expect(await layout(n), `${n} signed out`).toEqual(without);
    await nav(page, "pool");
    await page.getByRole("button", { name: "Add shared provider" }).click();
    await expect(dialogs(page)).toBeVisible();
    await settled(page);
    const onTop = await signedOutToast(page).evaluate((t) => { const r = t.getBoundingClientRect(); return [[4, 4], [r.width - 4, 4], [r.width / 2, r.height / 2], [4, r.height - 4]].every(([x, y]) => t.contains(document.elementFromPoint(r.left + x, r.top + y))); });
    expect(onTop, "something covers the notification").toBe(true);
    await signedOutToast(page).getByLabel("Close").click();
    await expect(signedOutToast(page)).toHaveCount(0);
    await expect(dialogs(page), "closing the notification leaves the dialog open").toBeVisible();
  });

  test("signed out: said on every page, signed in again with a code, the window continues by itself", async ({ page }) => {
    await fakePlugin(page, signedOut(1));
    await openPlugin(page, "people");
    const notice = signedOutToast(page);
    await expect(notice).toContainText("Company ChatGPT is signed out");
    await expect(page.locator("[data-sidebar=menu-badge]")).toContainText("1");
    await invariants(page);
    await notice.getByRole("button", { name: "Sign in again to Company ChatGPT" }).click();
    const dialog = dialogs(page);
    await expect(dialog).toContainText("KQ7M-4TZP");
    await expect(dialog.getByRole("link", { name: "Open the sign-in page" })).toHaveAttribute("href", "https://auth.openai.com/device");
    await expect(dialog).toHaveCount(0, { timeout: 6000 });
    await expect(notice).toHaveCount(0);
    await expect(page.locator("[data-sidebar=menu-badge]")).toHaveCount(0);
    await nav(page, "pool");
    await expandAll(page);
    await page.getByRole("button", { name: /^Company ChatGPT/ }).click();
    await expect(dialogs(page)).toContainText("renews by itself, last today");
    await expect(dialogs(page)).toContainText("Even split: each group may use 33.33% of the weekly limit.");
    await invariants(page);
  });

  for (const [what, name, deletes] of [["an API key", "Company DeepSeek key", "deletes its key"], ["a sign-in that ended", "Company ChatGPT", "deletes its sign-in"]] as const) {
    test(`disconnecting ${what}: asked first, then gone from the list, the notification and the sidebar`, async ({ page }) => {
      const s = await fakePlugin(page, signedOut(1));
      const account = s.accounts.find((a) => a.label === name)!;
      await openPlugin(page, "pool");
      await expandAll(page);
      const row = page.getByRole("button", { name: new RegExp(`^${name}`) });
      await row.click();
      await expectDanger(page, '[data-slot="sheet"] [data-variant="ghost-danger"]');
      await dialogs(page).getByRole("button", { name: "Disconnect" }).click();
      await expect(dialogs(page)).toContainText(`Disconnect ${name}?`);
      await expect(dialogs(page)).toContainText(deletes);
      await invariants(page);
      await dialogs(page).getByRole("button", { name: "Cancel" }).click();
      expect(s.calls.filter((c) => c.method === "DELETE")).toEqual([]);
      await row.click();
      await dialogs(page).getByRole("button", { name: "Disconnect" }).click();
      await dialogs(page).getByRole("button", { name: "Disconnect" }).click();
      await expect.poll(() => s.calls.filter((c) => c.method === "DELETE").at(-1)?.path).toBe(`/accounts/${account.id}`);
      await expect(row).toHaveCount(0);
      await expect(dialogs(page)).toHaveCount(0);
      const gone = name === "Company ChatGPT" ? 0 : 1; // the other shared account is still signed out
      if (!gone) await expect(signedOutToast(page)).toHaveCount(0);
      await expect(page.locator("[data-sidebar=menu-badge]")).toHaveCount(gone);
    });
  }

  test("dismissing keeps the error on the row, the provider and the sidebar", async ({ page }) => {
    await fakePlugin(page, signedOut(1));
    await openPlugin(page, "people");
    await signedOutToast(page).getByLabel("Close").click();
    await expect(signedOutToast(page)).toHaveCount(0);
    await nav(page, "pool");
    await expandAll(page);
    await page.getByRole("button", { name: /^Company ChatGPT/ }).click();
    await expect(dialogs(page)).toContainText("ChatGPT ended the sign-in.");
    await invariants(page);
    await page.keyboard.press("Escape");
    await expect(page.locator("[data-sidebar=menu-badge]")).toHaveCount(1);
    const row = page.locator("tr", { hasText: "Company ChatGPT" });
    await expect(row).toContainText("Signed out");
    const over = await row.locator("td").evaluateAll((tds) => tds.filter((t) => t.scrollWidth > t.clientWidth + 1).length);
    expect(over, "a cell's content runs into the next").toBe(0);
    await expect(row.getByRole("button", { name: "Sign in again to Company ChatGPT" })).toBeVisible();
    await page.getByRole("button", { name: "Collapse all" }).click();
    await expect(page.locator("[data-slot=provider-head] [data-slot=badge]").filter({ hasText: "1 signed out" }).first()).toBeVisible();
  });

  test("ten signed out at once: one notification, 'Show all' lists exactly those", async ({ page }) => {
    await fakePlugin(page, signedOut(10));
    await openPlugin(page, "people");
    const notice = signedOutToast(page);
    await expect(notice).toHaveCount(1);
    await expect(notice).toContainText("10 shared accounts are signed out");
    await expect(notice).toContainText("and 7 more");
    expect((await notice.boundingBox())!.height).toBeLessThan(200);
    await notice.getByRole("button", { name: "Show all 10" }).click();
    await expect(notice).toHaveCount(0);
    await expect(page.locator("main tbody tr", { hasText: "Signed out" })).toHaveCount(10);
    await expect(page.locator("main")).toContainText("10 accounts");
    await invariants(page);
  });

  test("the notification leaves by itself, the count stays; one that signs out later is told alone, the focus stays", async ({ page }) => {
    await page.clock.install();
    const s = await fakePlugin(page, signedOut(1));
    await openPlugin(page, "models");
    const notice = signedOutToast(page);
    await expect(notice).toContainText("Company ChatGPT is signed out");
    await page.clock.runFor(12_000);
    await expect(notice).toHaveCount(0);
    await expect(page.locator("[data-sidebar=menu-badge]")).toContainText("1");
    await page.locator("#m-q").focus();
    s.accounts.push(sharedLogin("a-late", "Company Gemini", "gemini", true));
    await page.clock.runFor(50_000);
    await expect(notice).toHaveCount(1);
    await expect(notice).toContainText("Company Gemini is signed out");
    await expect(page.locator("#m-q")).toBeFocused();
    await expect(page.locator("[data-sidebar=menu-badge]")).toContainText("2");
  });

  // ---------------------------------------------------------------- caps (8.2a)
  const openCaps = async (page: Page, s = story()) => {
    await fakePlugin(page, s);
    await openPlugin(page, "pool");
    await expandAll(page);
    await page.getByRole("button", { name: /^Company DeepSeek key/ }).click();
    await expect(page.locator("#cap-platform")).toBeVisible();
    await page.waitForTimeout(350);
    return s;
  };
  const bar = (page: Page) => dialogs(page).getByRole("region", { name: "Unsaved changes" });
  const save = (page: Page) => bar(page).getByRole("button", { name: "Save", exact: true }).click();

  test("caps: the even split, one changed and saved quietly, reset goes back", async ({ page }) => {
    const s = await openCaps(page);
    const drawer = dialogs(page), caps = drawer.getByRole("region", { name: "Group caps" });
    await expect(caps.locator("tbody tr")).toHaveCount(3);
    await expect(caps).toContainText("$30");
    await expect(drawer).toContainText("Even split: each group may use 33.33% ($66.66) a week.");
    await expect(bar(page)).toHaveCount(0);
    await invariants(page);
    await page.locator("#cap-platform").fill("");
    await page.locator("#cap-platform").pressSequentially("50");
    await expect(page.locator("#cap-platform")).toHaveValue("50");
    await expect(drawer).toContainText("$100 a week");
    await invariants(page);
    await save(page);
    await expect(bar(page)).toHaveCount(0);
    expect(s.calls.at(-1)).toEqual({ method: "PUT", path: "/accounts/a-shared-deepseek/caps", body: { caps: { "g-platform": 50 } } });
    await expect(page.locator(".toast, [data-slot=toast]")).toHaveCount(0);
    await drawer.getByRole("button", { name: "Reset to even split" }).click();
    await expect(page.locator("#cap-platform")).toHaveValue("33.33");
    await save(page);
    await expect(drawer).toContainText("Even split: each group may use");
    expect(s.calls.at(-1)!.body).toEqual({ caps: { "*": null, "g-platform": null, "g-design": null, "g-data": null } });
    await page.keyboard.press("Escape");
    await nav(page, "audit");
    await expect(page.locator("main")).toContainText("Shared caps changed");
  });

  test("caps: not below what the group spent, whole percents only; Discard restores", async ({ page }) => {
    await openCaps(page);
    await page.locator("#cap-platform").fill("10");
    await expect(page.locator("#cap-platform")).toHaveAttribute("aria-invalid", "true");
    await expect(page.locator("#cap-platform-err")).toHaveText("platform has spent $30 this week, so its cap can't go below 15% ($30).");
    await expect(bar(page).getByRole("button", { name: "Save", exact: true })).toBeDisabled();
    await page.locator("#cap-platform").fill("40.5");
    await expect(page.locator("#cap-platform-err")).toHaveText("Enter a whole percent from 0 to 100.");
    await invariants(page);
    await bar(page).getByRole("button", { name: "Discard" }).click();
    await expect(page.locator("#cap-platform")).toHaveValue("33.33");
    await expect(bar(page)).toHaveCount(0);
  });

  test("caps: the Unsaved changes bar never hides one (375/768/1440)", async ({ page }) => {
    await fakePlugin(page);
    await expectSavebarClear(page, async () => { await openPlugin(page, "pool"); await expandAll(page); await page.getByRole("button", { name: /^Company DeepSeek key/ }).click(); await page.waitForTimeout(350); },
      () => page.locator("#cap-data").fill("40"), "#cap-data", "[data-slot=sheet] [aria-label='Group caps'] tbody tr", "[data-slot=sheet-body]");
  });

  test("filters narrow the list; keyboard works in the dropdown", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page, "pool");
    await page.getByRole("combobox", { name: "Provider" }).focus();
    await page.keyboard.press("ArrowDown");
    await expect(page.getByRole("listbox")).toBeVisible();
    await invariants(page);
    await page.getByRole("option", { name: "DeepSeek" }).click();
    await expect(page.locator("main")).toContainText("1 account");
    await choose(page, "Status", "Paused by an admin");
    await expect(page.locator("main")).toContainText("No account matches");
  });

  test("design score: every rule of the approved mock holds on the built page (ui-contract.md)", async ({ page }) => {
    test.skip(!/^desktop/.test(test.info().project.name), "sweeps the widths itself");
    test.setTimeout(240_000);
    const states: [string, number, (() => Promise<unknown>)?][] = [
      ["one signed out", 1], ["ten", 10], ["120", 120], ["none", 0],
      ["menu", 1, async () => { const menu = page.getByRole("button", { name: "Open menu" }); if (await menu.isVisible()) { await menu.click(); await page.locator("[data-slot=sidebar][data-mobile]").waitFor(); } }],
      ["picker", 1, async () => { await page.getByRole("button", { name: "Add shared provider" }).click(); await page.locator("#sp-q").waitFor(); }],
      ["key form", 0, async () => { await page.getByRole("button", { name: "Add shared provider" }).click(); await dialogs(page).getByRole("button", { name: "Amazon Bedrock" }).click(); }],
      ["sign-in", 0, async () => { await page.getByRole("button", { name: "Add shared provider" }).click(); await dialogs(page).getByRole("button", { name: "Claude", exact: true }).click(); await page.getByRole("button", { name: "Sign in to Claude" }).click(); await page.getByRole("link", { name: "Continue with Claude" }).waitFor(); }],
      ["shared account", 1, async () => { await expandAll(page); await page.getByRole("button", { name: /^Company ChatGPT/ }).click(); await page.locator("#cap-data").waitFor(); }],
    ];
    const bad: string[] = [];
    for (const [w, h] of [[375, 812], [768, 1024], [1024, 768], [1440, 900]]) for (const [name, out, open] of states) {
      await page.setViewportSize({ width: w, height: h });
      await page.goto("about:blank"); // first: a request of the old page must not meet half-changed routes
      await page.unrouteAll({ behavior: "wait" });
      await fakePlugin(page, signedOut(out));
      await openPlugin(page, "pool");
      await expect(page.locator("h1")).toHaveText("Accounts");
      await open?.();
      await settled(page);
      for (const [id, rule, check] of CHECKS) { const r = await check(page); if (r !== true) bad.push(`${id} at ${w}px, ${name}: ${r} (${rule})`); }
    }
    expect(bad).toEqual([]);
  });

  test("the page keeps to the security policy: nothing blocked while dialogs, dropdowns and the drawer open", async ({ page }) => {
    const blocked: string[] = [];
    page.on("console", (m) => { if (/Content Security Policy|violates/i.test(m.text())) blocked.push(m.text()); });
    page.on("pageerror", (e) => blocked.push(String(e)));
    await openCaps(page);
    await page.keyboard.press("Escape");
    await choose(page, "Status", "Active");
    await page.getByRole("button", { name: "Add shared provider" }).click();
    await dialogs(page).getByRole("button", { name: "DeepSeek", exact: true }).click();
    await page.getByRole("combobox", { name: "Each group may use" }).click();
    expect(blocked).toEqual([]);
  });
});

// ------------------------------------------------------------------------------------- Models (design D28, task 10.5)
// The same checks as the approved mock's (admin-mock.spec.ts "plugin Models (D28)") against the built page, with the
// fake API holding 120 models of 6 makers. The audit rows themselves are checked at L1 (test_plugin_models.py).
test.describe("Models (D28)", () => {
  const open = async (page: Page) => { const s = await fakePlugin(page); await openPlugin(page, "models"); return s; };
  const findModel = async (page: Page, q: string, id: string) => {
    await page.locator("#m-q").fill(q);
    await page.locator(`[data-action="modelOpen"][data-id="${id}"]`).first().click();
    await expect(page.locator(".drawer")).toBeVisible();
    await page.waitForTimeout(350); // the one open animation
  };
  test("every table lines up", async ({ page }) => {
    await fakePlugin(page);
    await page.setViewportSize({ width: 1440, height: 1000 });
    await openPlugin(page);
    for (const tab of ["models", "pool", "people", "health"]) {
      await nav(page, tab);
      if (tab === "pool") await page.getByRole("button", { name: "Expand all" }).click();
      await page.waitForTimeout(300);
      await tablesAlign(page);
    }
  });

  const aboveFold = async (page: Page, sel: string) => {
    // polled: the first frames are drawn before the styles and fonts are in
    await expect.poll(async () => { const box = await page.locator(sel).first().boundingBox(); return box ? box.y + box.height : Infinity; }, { message: `${sel} sits above the fold` }).toBeLessThanOrEqual(page.viewportSize()!.height);
  };

  test("short names and prices sit above the fold with 120 models", async ({ page }) => {
    await fakePlugin(page);
    for (const [width, height] of [[1440, 900], [375, 812]]) {
      await page.setViewportSize({ width, height });
      await openPlugin(page, "models");
      await expect(page.locator("[data-kc-count]")).toHaveText("Showing 120 of 120 models");
      await aboveFold(page, '.page-head [data-action="aliasOpen"]');
      await aboveFold(page, '[role="tab"][data-value="short"]');
      await aboveFold(page, "[data-kc-prices]");
      await expect(page.locator("[data-kc-prices]")).toContainText("models.dev");
    }
  });

  test("sections start collapsed, search opens matches, dated versions fold", async ({ page }) => {
    test.slow(); // axe over 90 open rows
    await open(page);
    const toggles = page.locator('[data-action="mToggle"]');
    await expect(toggles).toHaveCount(6);
    for (const t of await toggles.all()) await expect(t).toHaveAttribute("aria-expanded", "false");
    await expect(page.locator(".models-stack tbody tr")).toHaveCount(0);
    await page.locator('[data-action="mAll"][data-open="1"]').click();
    for (const t of await toggles.all()) await expect(t).toHaveAttribute("aria-expanded", "true");
    await invariants(page);
    await page.locator("#m-q").fill("haiku");
    await expect(page.locator("[data-kc-count]")).toHaveText("Showing 4 of 120 models");
    await expect(toggles).toHaveCount(1);
    await expect(toggles.first()).toHaveText("Anthropic");
    const rows = page.locator(".models-stack tbody tr");
    await expect(rows).toHaveCount(2);
    await expect(rows.nth(0)).toContainText("claude-haiku-4-5");
    await expect(rows.nth(0)).toContainText("1 dated version");
    await expect(rows.nth(1)).toContainText("claude-3-5-haiku");
    await expect(page.locator(".models-stack")).not.toContainText("20251001"); // folded under its alias
    await page.locator("#m-maker").selectOption("openai");
    await expect(page.getByText("No model matches")).toBeVisible();
    await invariants(page);
  });

  test("model drawer shows LiteLLM's data and the routes", async ({ page }) => {
    await open(page);
    await findModel(page, "sonnet-4-5", "anthropic/claude-sonnet-4-5");
    const d = page.locator(".drawer");
    await expect(d).toContainText("200,000 tokens");
    await expect(d).toContainText("64,000 tokens");
    await expect(d).toContainText("$3.00 in, $15.00 out, $0.30 cache read");
    await expect(d.locator(".kv dt", { hasText: "Reasoning" }).locator("xpath=following-sibling::dd[1]")).toHaveText("Yes");
    await expect(d).toContainText("anthropic/claude-sonnet-4-5-20250929");
    await expect(d.locator(".route-list")).toContainText("Claude");
    await expect(d.locator(".route-list")).toContainText("GitHub Copilot");
    await expect(d.locator(".route-list")).toContainText("api.anthropic.com");
    await expect(d).toContainText("600 s gateway default");
    await d.locator(".not-editable summary").click();
    for (const t of ["Keys and endpoint", "Retries", "Message and thinking handling", "Rate limits and order", "Prices"]) await expect(d.locator(".not-editable")).toContainText(t);
    await expect(d).not.toContainText("@");
    await invariants(page);
  });

  test("short name from the model drawer shows on the row", async ({ page }) => {
    const s = await open(page);
    await findModel(page, "opus-4-1", "anthropic/claude-opus-4-1");
    await page.locator('.drawer [data-action="aliasOpen"]').click();
    await expect(page.locator("#al-target")).toHaveValue("anthropic/claude-opus-4-1");
    await page.locator("#al-name").fill("opus");
    await page.locator('[data-action="aliasAdd"]').click();
    await expect(page.locator(".drawer")).toContainText("opus");
    expect(s.calls.at(-1)).toEqual({ method: "PUT", path: "/short-names/opus", body: { target: "anthropic/claude-opus-4-1" } });
    await expect(page.locator(".toast, [data-slot=toast]")).toHaveCount(0); // the drawer shows it
    await page.keyboard.press("Escape");
    await expect(page.locator('[data-id="anthropic/claude-opus-4-1"] .alias-chip')).toHaveText("opus");
    await expect(page.locator('[role="tab"][data-value="short"]')).toContainText("4");
    // the same word again is refused
    await page.locator('.page-head [data-action="aliasOpen"]').click();
    await page.locator("#al-name").fill("opus");
    await page.locator('[data-action="aliasAdd"]').click();
    await expect(page.locator(".modal")).toContainText('"opus" is already used.');
    await page.locator('[data-action="aliasCancel"]').click();
    await page.locator('[role="tab"][data-value="short"]').click();
    await expectDanger(page, '[data-action="aliasRm"]');
    await page.locator('[data-action="aliasRm"][data-alias="opus"]').click();
    await expect(page.locator("tbody")).not.toContainText("opus");
    expect(s.calls.at(-1)).toMatchObject({ method: "DELETE", path: "/short-names/opus" });
    await invariants(page);
  });

  test("model timeouts: bounds checked, saved quietly", async ({ page }) => {
    const s = await open(page);
    await findModel(page, "o3-pro", "openai/o3-pro");
    const d = page.locator(".drawer");
    await expect(d).toContainText("300 s this model");
    await d.locator('[data-action="modelEdit"]').click();
    await page.locator("#st-stream").fill("700");
    await expect(d).toContainText("At most 600 s.");
    await expect(page.locator('[data-action="editSave"]')).toBeDisabled();
    await page.locator("#st-timeout").fill("60");
    await page.locator("#st-stream").fill("90");
    await expect(d).toContainText("At most the whole-answer timeout.");
    await page.locator("#st-stream").fill("45");
    await page.locator('[data-action="editSave"]').click();
    await expect(d).toContainText("Saved. The next request uses it.");
    await expect(d).toContainText("60 s this model");
    expect(s.calls.at(-1)).toEqual({ method: "PUT", path: "/model-settings/openai/o3-pro", body: { timeout: 60, stream_timeout: 45, was: { stream_timeout: 300 } } });
    await expectQuietDrawerEdit(page);
    await invariants(page);
  });

  test("a model's settings can be cleared back to the route or gateway values", async ({ page }) => {
    const s = await open(page);
    await findModel(page, "o3-pro", "openai/o3-pro");
    await page.locator('.drawer [data-action="modelEdit"]').click();
    await page.locator('[data-action="modelClear"]').click();
    await expect(page.locator(".drawer")).toContainText("120 s gateway default");
    expect(s.calls.at(-1)).toMatchObject({ method: "DELETE", path: "/model-settings/openai/o3-pro" });
  });

  test("route headers are write-only and checked", async ({ page }) => {
    test.slow(); // five refused names, one drawer render each
    const s = await open(page);
    await findModel(page, "deepseek-chat", "deepseek/deepseek-chat");
    await page.locator('.drawer [data-action="routeOpen"]').click();
    const d = page.locator(".drawer");
    await expect(d.locator('[data-header="X-Egress-Token"]')).toContainText("Set, hidden");
    for (const [name, why] of [["authorization", "KeyConnect sets the key."], ["Anthropic-Beta", "KeyConnect or LiteLLM sets this header."],
      ["X-LiteLLM-Tags", "KeyConnect or LiteLLM sets this header."], ["Content-Type", "KeyConnect or LiteLLM sets this header."], ["bad name", "Use letters, digits and dashes"]]) {
      await page.locator("#hd-name").fill(name);
      await page.locator("#hd-value").fill("v1");
      await d.locator('[data-action="hdrAdd"]').click();
      await expect(d).toContainText(why);
    }
    const secret = "egress-7f2c-91aa-0b3d-new";
    await page.locator("#hd-name").fill("X-Cost-Center");
    await page.locator("#hd-value").fill(secret);
    await d.locator('[data-action="hdrAdd"]').click();
    await page.locator('[data-action="editSave"]').click();
    await expect(d).toContainText("Saved. Accounts pick it up within a minute.");
    await expect(d.locator('[data-header="X-Cost-Center"]')).toContainText("Set, hidden");
    // the kept token goes up as null (the server keeps its stored value), the new one with its value, once
    expect(s.calls.at(-1)).toEqual({ method: "PUT", path: "/route-settings/deepseek", body: { timeout: 300, stream_timeout: 60, headers: { "X-Egress-Token": null, "X-Cost-Center": secret }, was: { timeout: 300, stream_timeout: 60, headers: ["X-Egress-Token"] } } });
    expect(await page.evaluate((v) => document.documentElement.outerHTML.includes(v), secret), "a header value never reaches the page").toBe(false);
    expect(await page.evaluate((v) => document.documentElement.outerHTML.includes(v), "egress-7f2c-91aa-0b3d")).toBe(false);
    await expectQuietDrawerEdit(page);
    await invariants(page);
  });

  test("subscription route has no header field", async ({ page }) => {
    await open(page);
    await findModel(page, "sonnet-4-5", "anthropic/claude-sonnet-4-5");
    await page.locator('.drawer [data-action="routeOpen"][data-route="claude"]').click();
    await expect(page.locator(".drawer")).toContainText("Subscription sign-ins send only what the provider's own app sends.");
    await expect(page.locator("#hd-name")).toHaveCount(0);
    await invariants(page);
  });

  test("a refusal from the server shows in the drawer and nothing is saved", async ({ page }) => {
    const s = await open(page);
    await findModel(page, "deepseek-chat", "deepseek/deepseek-chat");
    await page.locator('.drawer [data-action="routeOpen"]').click();
    await page.locator("#st-timeout").fill("500");
    await page.route("**/kc-plugin/api/route-settings/deepseek", (r) => r.fulfill({ status: 400, contentType: "application/json", body: JSON.stringify({ error: { type: "keyconnect_bad_request", message: "LiteLLM is busy.", code: 400 } }) }));
    await page.locator('[data-action="editSave"]').click();
    await expect(page.locator(".drawer [role=alert]")).toContainText("LiteLLM is busy.");
    expect(s.routeSettings.deepseek.timeout).toBe(300);
  });
});

// Task 8.11: one named test per issue raised in review, shared with admin-mock.spec.ts.
test.describe("review issues (task 8.11)", () => {
  reviewIssueTests(async (page, tab) => { await fakePlugin(page); await openPlugin(page, tab); });
});

// Every dropdown has a search field (user: "all selectors should have a search bar"): shadcn/ui Combobox (lib/select-search.jsx).
test.describe("searchable dropdowns", () => {
  const list = (page: Page) => page.locator("[data-slot=combobox-content]");
  const search = (page: Page) => list(page).getByRole("combobox");

  test("200 members: each has their own role choice; choosing Group admin saves at once", async ({ page }) => {
    const s = story(), one = s.people.find((p: any) => p.home === "g-platform" && !p.roles?.length) ?? s.people[1];
    for (let i = 0; i < 200; i++) s.people.push({ ...one, user_id: `u-x${i}`, id: `u-x${i}`, name: `Person ${i}`, email: `mail${i}@northwind.test`, roles: [] });
    await fakePlugin(page, s);
    await openPlugin(page, "groups");
    const field = page.locator("#role-u-x187");
    await expect(field).toHaveValue("member");
    await field.selectOption("group-admin");
    await expect(field).toHaveValue("group-admin");
    expect(s.calls.at(-1)).toMatchObject({ method: "POST", path: "/groups/g-platform/admins", body: { user_id: "u-x187" } });
    await invariants(page);
  });

  test("every dropdown of every page opens with a focused search field; Escape closes only the list", async ({ page }) => {
    test.slow();
    await fakePlugin(page);
    for (const tab of ["groups", "models", "pool", "people", "health", "audit"]) {
      await openPlugin(page, tab);
      await page.reload();
      await expect(page.locator("h1")).toBeVisible();
      if (tab === "groups") await page.locator('[data-action="grpMore"]').click();
      const fields = page.locator("#main select:visible, #main [data-slot=select]:visible");
      for (let i = 0; i < await fields.count(); i++) {
        await fields.nth(i).click();
        await expect(search(page), `${tab}, dropdown ${i + 1}`).toBeFocused();
        await page.keyboard.press("Escape");
        await expect(list(page)).toHaveCount(0);
      }
    }
    await openPlugin(page, "people");
    await page.reload();
    await page.locator('[data-action="addOpen"]').first().click();
    await page.locator("#ad-group").click();
    await search(page).fill("des");
    await page.keyboard.press("Enter");
    await expect(page.locator("#ad-group")).toHaveValue("design");
    await page.locator("#ad-group").click();
    await expect(search(page)).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(list(page)).toHaveCount(0);
    await expect(page.locator("#overlay-root [role=dialog]"), "the dialog stays").toBeVisible();
  });
});

test.describe("two admins change the same thing", () => {
  test("group rules: the conflict offers Reload, which shows the other's values, and the next save works", async ({ page }) => {
    const s = await fakePlugin(page), rules = () => s.groups[0].rules;
    s.accounts = s.accounts.filter((a: any) => a.owner); // no limit above the bounds: no question before saving
    await openPlugin(page, "groups");
    await page.locator("#r-biggestGift").selectOption("20");
    rules().leftoverMargin = 25; rules().biggestGift = 45; // the other admin's save
    const bar = page.getByRole("region", { name: "Unsaved changes" });
    await bar.getByRole("button", { name: "Save" }).click();
    await expect(bar).toContainText("Changed by someone else, reload.");
    await expect(bar.getByRole("button", { name: "Save" })).toBeDisabled();
    await bar.getByRole("button", { name: "Reload" }).click();
    await expect(bar).toHaveCount(0);
    await expect(page.locator("#r-biggestGift")).toHaveValue("45");
    await page.locator("#r-biggestGift").selectOption("20");
    await bar.getByRole("button", { name: "Save" }).click();
    await expect(bar).toHaveCount(0);
    expect(rules()).toMatchObject({ biggestGift: 20, leftoverMargin: 25 });
  });

  test("model and route timeouts: the second save is refused, Reload shows the first", async ({ page }) => {
    const s = await fakePlugin(page), drawer = page.locator(".drawer");
    await openPlugin(page, "models");
    await page.locator("#m-q").fill("deepseek-chat");
    await page.locator('[data-row-main][data-id="deepseek/deepseek-chat"]').click();
    await drawer.locator('[data-action="modelEdit"]').click();
    await page.locator("#st-timeout").fill("90");
    s.modelSettings["deepseek/deepseek-chat"] = { timeout: 400 };
    await drawer.getByRole("button", { name: "Save" }).click();
    await expect(drawer).toContainText("Changed by someone else, reload.");
    expect(s.modelSettings["deepseek/deepseek-chat"]).toEqual({ timeout: 400 });
    await drawer.getByRole("button", { name: "Reload" }).click();
    await expect(drawer).toContainText("400 s");
    await drawer.locator('[data-action="modelEdit"]').click();
    await page.locator("#st-timeout").fill("90");
    await drawer.getByRole("button", { name: "Save" }).click();
    await expect(drawer).toContainText("Saved.");
    expect(s.modelSettings["deepseek/deepseek-chat"]).toEqual({ timeout: 90 });
    await drawer.locator('[data-action="routeOpen"]').first().click();
    await page.locator("#st-timeout").fill("100");
    s.routeSettings.deepseek.timeout = 500;
    await drawer.getByRole("button", { name: "Save" }).click();
    await drawer.getByRole("button", { name: "Reload" }).click();
    await expect(page.locator("#st-timeout")).toHaveValue("500");
    await page.locator("#st-timeout").fill("100");
    await drawer.getByRole("button", { name: "Save" }).click();
    await expect(drawer).toContainText("Saved.");
    expect(s.routeSettings.deepseek).toMatchObject({ timeout: 100, headers: { "X-Egress-Token": "egress-7f2c-91aa-0b3d" } });
  });
});

// Every kind of dialog: Tab goes round inside, Escape closes it from any place in it, the focus returns to what opened it.
test.describe("keyboard in dialogs and drawers", () => {
  const OPENERS: [string, string, string][] = [
    ["groups", '[data-action="grpNew"]', "dialog"], ["groups", '[data-action="grpDelete"]', "dialog"], ["people", '[data-action="addOpen"]', "dialog"],
    ["people", '[data-action="personOpen"][data-id="u-bob"]', "drawer"], ["people", '[data-action="keyRevoke"][data-id="k-1"]', "dialog"], ["models", '[data-action="modelOpen"] >> nth=0', "drawer"],
    ["pool", 'main button[data-row-main]:visible >> nth=1', "React drawer"], ["pool", 'main button:has-text("Add shared provider")', "React dialog"], ["pool", 'main button:has-text("End gift")', "React dialog"],
  ];
  for (const framed of [false, true]) for (const [tab, opener, kind] of OPENERS) {
    test(`${tab}, ${opener} (${kind})${framed ? " inside LiteLLM" : ""}`, async ({ page }) => {
      await fakePlugin(page);
      if (framed) await page.setViewportSize({ width: 1300, height: 850 }); // the stand-in's frame is 1200 px wide
      if (framed) await page.goto(`${ORIGIN}/frame.html`); else await openPlugin(page, tab);
      if (framed) { const f = page.frames().find((x) => x.url().includes("/kc-plugin/"))!; await expect(page.frameLocator("#f").locator("h1")).toBeVisible(); await f.evaluate((t) => { location.hash = t; }, tab); }
      const root = framed ? page.frameLocator("#f") : page, frame = framed ? page.frames().find((x) => x.url().includes("/kc-plugin/"))! : page.mainFrame();
      const from = root.locator(opener).first();
      if (tab === "pool" || tab === "models") await root.getByRole("button", { name: "Expand all" }).click();
      const inside = () => frame.evaluate(() => { const a = document.activeElement!; return !!a.closest("[role=dialog]") || a.matches("[data-base-ui-focus-guard]") ? "" : a.outerHTML.slice(0, 90); });
      const stops = await (async () => { await from.focus(); await page.keyboard.press("Enter"); await expect(dialogs(root)).toHaveCount(1); await expect.poll(inside).toBe("");
        return dialogs(root).locator("button:visible, input:visible, select:visible, a:visible, [tabindex]:visible").count(); })();
      for (const step of ["Tab", "Shift+Tab"]) for (let i = 0; i < Math.min(stops, 25) + 2; i++) {
        await page.keyboard.press(step);
        expect(await frame.evaluate(() => document.hasFocus()), `${step} ${i + 1} stays in the frame`).toBe(true);
        expect(await inside(), `${step} ${i + 1} stays in the ${kind}`).toBe("");
      }
      await page.keyboard.press("Escape");
      await expect(dialogs(root)).toHaveCount(0);
      await expect(from).toBeFocused();
    });
  }

  for (const framed of [false, true]) test(`the phone menu${framed ? " inside LiteLLM" : ""}: Tab stays inside, Escape closes it, focus returns to the menu button`, async ({ page }) => {
    await fakePlugin(page);
    await page.setViewportSize({ width: 390, height: 844 });
    if (framed) { await page.goto(`${ORIGIN}/frame.html`); await page.locator("#f").evaluate((f) => { f.style.width = "380px"; }); } else await openPlugin(page);
    const root = framed ? page.frameLocator("#f") : page, frame = framed ? page.frames().find((x) => x.url().includes("/kc-plugin/"))! : page.mainFrame();
    const button = root.getByRole("button", { name: "Open menu" }), menu = root.locator("[data-slot=sidebar][data-mobile]");
    await button.focus();
    await page.keyboard.press("Enter");
    await expect(menu).toBeVisible();
    const inside = () => frame.evaluate(() => { const a = document.activeElement!; return document.hasFocus() && (!!a.closest("[data-slot=sidebar]") || a.matches("[data-base-ui-focus-guard]")); });
    await expect.poll(inside).toBe(true);
    for (const step of ["Tab", "Shift+Tab"]) for (let i = 0; i < 12; i++) { await page.keyboard.press(step); expect(await inside(), `${step} ${i + 1}`).toBe(true); }
    await page.keyboard.press("Escape");
    await expect(menu).toHaveCount(0);
    await expect(button).toBeFocused();
    await button.click();
    await expect.poll(inside).toBe(true);
    await page.keyboard.press("Escape");
    await expect(menu).toHaveCount(0);
    await expect(button).toBeFocused();
  });

  test("a confirmation over the account panel: Escape returns to the account's row, also after its data was loaded again", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page, "pool");
    await page.getByRole("button", { name: "Expand all" }).click();
    const row = page.locator("main button[data-row-main]").nth(1);
    await row.focus();
    await page.keyboard.press("Enter");
    await dialogs(page).getByRole("button", { name: "Pause for everyone" }).click();
    await expect(dialogs(page)).toContainText("KeyConnect stops routing");
    await page.keyboard.press("Escape");
    await expect(dialogs(page)).toHaveCount(0);
    await expect(row).toBeFocused();
    await page.keyboard.press("Enter");
    await dialogs(page).getByRole("button", { name: "Pause for everyone" }).click();
    await dialogs(page).getByRole("button", { name: "Pause account" }).click();
    await expect(dialogs(page)).toHaveCount(0);
    await expect(row).toBeFocused();
  });
});

test("one of something is not many, and no words are missing before the first price list", async ({ page }) => {
  const s = story();
  s.keys = s.keys.slice(0, 1); s.health = s.health.filter((c: any) => c.id !== "redis").slice(0, 1); s.oneModel = true;
  s.audit = [{ ...s.audit[1], before: { spareMovable: true, askExpiryDays: 7, sortKeys: ["reset"] }, after: { spareMovable: false, askExpiryDays: 1, sortKeys: ["reset", "planType"] } }];
  await fakePlugin(page, s);
  const texts: string[] = [];
  for (const tab of ["groups", "people", "pool", "models", "health", "audit"]) {
    await page.goto("about:blank");
    await openPlugin(page, tab);
    await expect(page.locator("h1").first()).toBeVisible();
    texts.push(await page.locator("main").innerText());
  }
  await page.goto("about:blank");
  await openPlugin(page, "models");
  await page.locator('[data-action="modelOpen"]').first().click();
  texts.push(await page.locator(".drawer").innerText());
  const all = texts.join("\n");
  expect(all.match(/\b1 (models|accounts|people|keys|checks|days|requests|members|hours|minutes)\b/g)).toBeNull();
  expect(all).toContain("Prices and limits are not loaded yet.");
  expect(all).not.toMatch(/from not loaded|updated not yet|From ,/);
  expect(texts[5]).toContain("members may use shared tokens before their own: no");
  expect(texts[5]).toContain("unanswered asks end after 1 day");
  expect(texts[5]).toContain("resets first, plan type");
  expect(texts[5]).not.toMatch(/spareMovable|askExpiry|sortKeys|planType/);
});
