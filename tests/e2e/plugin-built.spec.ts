// L3 on the built KeyConnect plugin (realm admins) with the fake plugin API (plugin-fake.ts), in desktop light/dark
// and phone: every page, the claim origin check, text-only rendering, first run in at most 4 clicks, Add people, the
// invite link maximum, Groups writes and the quiet-page rules (admin-plugin; tasks 6.3, 6.15, 8.4, 8.7, 8.8, 8.10,
// 8.12, 8.13). The stack L3 (plugin.spec.ts) drives the same pages through the real LiteLLM and keyconnect-api.
import { expect, test, type Page } from "@playwright/test";
import { expectDanger, expectHealthRows, expectPanelGaps, expectQuietDrawerEdit, expectSavebarClear, invariants } from "./admin-invariants";
import { reviewIssueTests } from "./admin-quiet";
import { fakePlugin, openPlugin, ORIGIN, story } from "./plugin-fake";

const isPhone = (page: Page) => (page.viewportSize()?.width ?? 1440) < 640;
const nav = async (page: Page, tab: string) => {
  await page.locator(`.pl-nav [data-action="tab"][data-value="${tab}"]`).click();
};

test.describe("plugin shell", () => {
  test("every page opens from the nav and passes the invariants", async ({ page }) => {
    test.slow();
    await fakePlugin(page);
    await openPlugin(page);
    for (const [tab, h1] of [["groups", "Groups"], ["models", "Models"], ["pool", "Accounts and providers"], ["people", "People"], ["keys", "Keys"],
      ["requests", "Requests"], ["health", "Health"], ["audit", "Audit log"]]) {
      await nav(page, tab);
      await expect(page.locator("h1")).toHaveText(h1);
      await expect(page.locator(`.pl-nav [data-value="${tab}"]`)).toHaveAttribute("aria-current", "page");
      await invariants(page);
    }
    const usage = page.locator("a[data-usage]");
    await expect(usage).toHaveAttribute("href", "https://keyconnect.northwind.test/metrics?scope=all");
    await expect(usage).toHaveAttribute("target", "_blank");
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
    await context.route(`${EVIL}/**`, (r) => r.fulfill({ status: 200, contentType: "text/html", body: `<!doctype html><iframe id="f" src="${ORIGIN}/kc-plugin/" title="x"></iframe><script>document.getElementById("f").addEventListener("load", e => e.target.contentWindow.postMessage({type: "litellm-auth", session_claim: "stolen"}, "*"));</script>` }));
    await page.goto(`${EVIL}/x.html`);
    await expect(page.frameLocator("#f").locator(".pl-ident")).toContainText("waiting for LiteLLM");
    await page.waitForTimeout(500);
    expect(s.authCalls).toBe(0);
  });
});

test.describe("first run and adding people", () => {
  test("a fresh install: group and first person in at most 4 clicks, password shown once with Copy", async ({ page }) => {
    const s = await fakePlugin(page, story({ empty: true }));
    await openPlugin(page);
    await expect(page.locator("h1")).toHaveText("Welcome to KeyConnect");
    let clicks = 0;
    const click = async (loc: ReturnType<Page["locator"]>) => { clicks++; await loc.click(); };
    await page.locator("#fr-name").fill("team");
    await click(page.getByRole("button", { name: "Create group" }));
    await expect(page.locator("h1")).toHaveText("People");
    await expect(page.locator('[data-action="addOpen"]')).toBeFocused();
    await expect(page.locator("#toast-root .toast")).toHaveCount(0);
    await click(page.locator('[data-action="addOpen"]'));
    await page.locator("#ad-name").fill("Nina Berg");
    await page.locator("#ad-email").fill("nina.berg@northwind.dev");
    await click(page.getByRole("button", { name: "Add person" }));
    await expect(page.getByRole("dialog")).toContainText("Nina Berg was added to team");
    await expect(page.locator(".secret")).toHaveText("Tq7mZr4KxPa2Wn9e");
    await expect(page.getByRole("dialog").getByRole("button", { name: "Copy" })).toBeVisible();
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
    await expect(page.getByRole("dialog")).toContainText("Someone with this email is already in KeyConnect.");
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
    await expect(page.getByRole("dialog")).toContainText("A group named data already exists.");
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
    await expect(page.getByRole("dialog")).toContainText("Johnny Reyes's Claude Max limit 70% to 60%");
    await page.getByRole("button", { name: "Save and clamp" }).click();
    await expect(page.locator(".savebar")).toHaveCount(0);
    expect(s.calls.at(-1)!.path).toBe("/groups/g-platform/rules");
  });

  test("the Unsaved changes bar never hides the content under it (375/768/1440)", async ({ page }) => {
    await fakePlugin(page);
    await expectSavebarClear(page, () => openPlugin(page), () => page.locator(".chips .chip-toggle").last().click(),
      ".chips", ".settings > section:last-child li");
  });

  test("spare tokens switch: on by default, turning it off confirms that queues end with them (9.2)", async ({ page }) => {
    const s = await fakePlugin(page);
    await openPlugin(page);
    const sw = page.getByRole("switch", { name: "Members can move the group's spare tokens in their queue" });
    await expect(sw).toBeChecked();
    await sw.uncheck();
    await expect(page.getByRole("region", { name: "Unsaved changes" })).toBeVisible();
    await page.getByRole("button", { name: "Save", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("Every member of platform gets the group's spare tokens back at the end of their queue.");
    await invariants(page);
    await dialog.locator('[data-action="commitRules"]').click();
    await expect(page.getByRole("region", { name: "Unsaved changes" })).toHaveCount(0);
    await expect(sw).not.toBeChecked();
    expect(s.calls.at(-1)).toMatchObject({ path: "/groups/g-platform/rules", body: { rules: { spareMovable: false } } });
    // turning it on again needs no confirmation
    await sw.check();
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.getByRole("region", { name: "Unsaved changes" })).toHaveCount(0);
    await expect(sw).toBeChecked();
    expect(s.calls.at(-1)).toMatchObject({ path: "/groups/g-platform/rules", body: { rules: { spareMovable: true } } });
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

  test("a temporary password for a realm admin is refused", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page, "people");
    await page.locator('[data-action="personOpen"][data-id="u-ben"]').click();
    await page.getByRole("button", { name: "Set a temporary password" }).click();
    await expect(page.locator(".drawer")).toContainText("Admins reset their own password with Forgot password?");
  });
});

test.describe("Accounts, Health, Models", () => {
  test("provider panels start collapsed, Expand all opens them, pausing a provider confirms first", async ({ page }) => {
    const s = await fakePlugin(page);
    await openPlugin(page, "pool");
    await expect(page.locator(".prov-toggle[aria-expanded='true']")).toHaveCount(0);
    await page.getByRole("button", { name: "Expand all" }).click();
    await expect(page.locator(".prov-toggle[aria-expanded='false']")).toHaveCount(0);
    await page.getByRole("button", { name: "Pause Claude" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Pause Claude" }).click();
    await expect(page.getByRole("button", { name: "Resume Claude" })).toBeVisible();
    expect(s.calls.at(-1)!.path).toBe("/providers/anthropic/pause");
  });

  test("Add shared provider: API keys only, a refused key stays in the dialog, then listed with each group's cap (8.2)", async ({ page }) => {
    const s = await fakePlugin(page);
    await openPlugin(page, "pool");
    await page.getByRole("button", { name: "Add shared provider" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("Subscription sign-ins (Claude, ChatGPT and the like) can't be shared with all groups");
    await expect(page.locator("#sp-prov option")).toHaveText(["DeepSeek", "OpenAI API", "Mistral", "Anthropic API"]);
    const labels = await dialog.locator(".field > label").allTextContents();
    expect(labels.slice(0, 2).map((l) => l.trim())).toEqual(["Provider", "Name (optional)"]);
    await expect(page.locator("#sp-name")).toHaveAttribute("placeholder", "Company DeepSeek key");
    await expect(page.locator("#sp-name")).toHaveAttribute("maxlength", "40");
    await expect(dialog).toContainText("An even split by default. Change it per group in the provider's caps later.");
    await page.locator("#sp-key").fill("not-a-key");
    await page.getByRole("button", { name: "Check and add" }).click();
    await expect(dialog).toContainText("This doesn't look like a key for this provider.");
    await page.locator("#sp-key").fill("sk-company-91ab");
    await page.locator("#sp-cap").selectOption("50");
    await page.getByRole("button", { name: "Check and add" }).click();
    await expect(dialog).toHaveCount(0);
    expect(s.calls.at(-1)).toEqual({ method: "POST", path: "/accounts/shared", body: { provider: "deepseek", label: null, api_key: "sk-company-91ab", weekly_budget_usd: 200, group_cap_pct: 50 } });
    expect(JSON.stringify(await page.evaluate(() => ({ ...localStorage, ...sessionStorage })))).not.toContain("sk-company");
    await page.getByRole("button", { name: "Expand all" }).click();
    await expect(page.locator('[data-action="poolDetail"][data-id="a-shared-5"]')).toContainText("DeepSeek (shared)");
    await page.locator('[data-action="poolDetail"][data-id="a-shared-5"]').click();
    const drawer = page.locator(".drawer");
    await expect(drawer).toContainText("DeepSeek (shared)");
    await expect(drawer).toContainText("shared with all groups");
    await expect(drawer).toContainText("ends 91ab, stored encrypted");
    await expect(drawer.getByRole("table", { name: "Group caps" })).toContainText("50% · $100");
    await expect(drawer).not.toContainText("sk-company");
    await invariants(page);
  });

  test("a group account names its group and manager, pauses and disconnects, and has no add button (9.10)", async ({ page }) => {
    const s = await fakePlugin(page);
    await openPlugin(page, "pool");
    await page.getByRole("button", { name: "Expand all" }).click();
    const row = page.locator('[data-action="poolDetail"][data-id="a-team-claude"]');
    await expect(row.locator("small")).toHaveText("Group account · platform · managed by Ana Kovacs");
    const [cell, status] = await Promise.all([row.boundingBox(), page.locator("tr", { has: row }).locator("td").nth(1).boundingBox()]);
    if (!isPhone(page)) expect(cell!.x + cell!.width).toBeLessThanOrEqual(status!.x); // the long line wraps, never under Status
    await expect(page.locator('[data-action="poolDetail"][data-id="a-shared-deepseek"] small')).toContainText("Shared with all groups");
    await expect(page.locator(".link-cell small", { hasText: "Shared with all groups" })).toHaveCount(1);
    await expect(page.locator(".page-head button")).toHaveText(["Add shared provider"]); // connecting one: the web client
    await expect(page.getByRole("button", { name: /^(add|connect)\b.*group account/i })).toHaveCount(0);
    await row.click();
    const drawer = page.locator(".drawer");
    await expect(drawer).toContainText("Group account · platform · managed by Ana Kovacs");
    await expect(drawer).toContainText("platform's spare tokens only");
    await expect(drawer).not.toContainText("Shared with all groups");
    await drawer.getByRole("button", { name: "Pause for everyone" }).click();
    await expect(page.getByRole("dialog")).toContainText("platform's group account Team Claude");
    await page.getByRole("dialog").getByRole("button", { name: "Pause account" }).click();
    await expect.poll(() => s.calls.at(-1)?.path).toBe("/accounts/a-team-claude/pause");
    await row.click();
    await page.locator(".drawer").getByRole("button", { name: "Resume" }).click();
    await expect.poll(() => s.calls.at(-1)?.path).toBe("/accounts/a-team-claude/resume");
    await row.click();
    await expectDanger(page, '.drawer [data-action="gaDisconnect"]');
    await page.locator(".drawer").getByRole("button", { name: "Disconnect" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Disconnect" }).click();
    await expect.poll(() => s.calls.at(-1)).toMatchObject({ method: "DELETE", path: "/accounts/a-team-claude" });
    await expect(row).toHaveCount(0);
    await invariants(page);
  });

  test("Add shared provider: a chosen Name is sent and listed; a duplicate is refused with the account-name message", async ({ page }) => {
    const s = await fakePlugin(page);
    await openPlugin(page, "pool");
    await page.getByRole("button", { name: "Add shared provider" }).click();
    const dialog = page.getByRole("dialog");
    await page.locator("#sp-name").fill("company deepseek KEY");
    await page.locator("#sp-key").fill("sk-company-91ab");
    await page.getByRole("button", { name: "Check and add" }).click();
    await expect(dialog).toContainText("You already have an account named 'Company DeepSeek key'.");
    await expect(page.locator("#sp-name")).toHaveValue("company deepseek KEY");
    await invariants(page);
    await page.locator("#sp-name").fill("Research DeepSeek key");
    await page.locator("#sp-key").fill("sk-company-91ab");
    await page.getByRole("button", { name: "Check and add" }).click();
    await expect(dialog).toHaveCount(0);
    expect((s.calls.at(-1)!.body as { label: string }).label).toBe("Research DeepSeek key");
    await page.getByRole("button", { name: "Expand all" }).click();
    await expect(page.locator("main")).toContainText("Research DeepSeek key");
  });

  test("a shared provider's drawer shows each group's cap and spend this week", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page, "pool");
    await page.getByRole("button", { name: "Expand all" }).click();
    await expect(page.locator('[data-action="poolDetail"][data-id="a-shared-deepseek"]')).toContainText("Shared with all groups");
    await page.locator('[data-action="poolDetail"][data-id="a-shared-deepseek"]').click();
    const caps = page.locator(".drawer").getByRole("table", { name: "Group caps" });
    await expect(caps.locator("tbody tr")).toHaveCount(3);
    await expect(caps).toContainText("$30.00");
    await expect(page.locator(".drawer")).toContainText("after own accounts and the group's spare tokens");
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
    const tabs = ["groups", "models", "pool", "people", "keys", "requests", "health", "audit"];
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
  const aboveFold = async (page: Page, sel: string) => {
    const box = await page.locator(sel).first().boundingBox();
    expect(box, `${sel} is rendered`).not.toBeNull();
    expect(box!.y + box!.height, `${sel} sits above the fold`).toBeLessThanOrEqual(page.viewportSize()!.height);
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
    await expect(page.locator("#toast-root .toast")).toHaveCount(0); // the drawer shows it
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
    expect(s.calls.at(-1)).toEqual({ method: "PUT", path: "/model-settings/openai/o3-pro", body: { timeout: 60, stream_timeout: 45 } });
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
    expect(s.calls.at(-1)).toEqual({ method: "PUT", path: "/route-settings/deepseek", body: { timeout: 300, stream_timeout: 60, headers: { "X-Egress-Token": null, "X-Cost-Center": secret } } });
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
