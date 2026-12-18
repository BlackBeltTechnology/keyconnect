// L3 on the built KeyConnect plugin (realm admins) with the fake plugin API (plugin-fake.ts), in desktop light/dark
// and phone: every page, the claim origin check, text-only rendering, first run in at most 4 clicks, Add people, the
// invite link maximum, Groups writes and the quiet-page rules (admin-plugin; tasks 6.3, 6.15, 8.4, 8.7, 8.8, 8.10,
// 8.12, 8.13). The stack L3 (plugin.spec.ts) drives the same pages through the real LiteLLM and keyconnect-api.
import { expect, test, type Page } from "@playwright/test";
import { expectDanger, expectHealthRows, expectPanelGaps, expectQuietDrawerEdit, expectSavebarClear, invariants } from "./admin-invariants";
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
    await expect(page.locator('[data-action="poolDetail"][data-id="a-shared-4"]')).toContainText("DeepSeek (shared)");
    await page.locator('[data-action="poolDetail"][data-id="a-shared-4"]').click();
    const drawer = page.locator(".drawer");
    await expect(drawer).toContainText("DeepSeek (shared)");
    await expect(drawer).toContainText("shared with all groups");
    await expect(drawer).toContainText("ends 91ab, stored encrypted");
    await expect(drawer.getByRole("table", { name: "Group caps" })).toContainText("50% · $100");
    await expect(drawer).not.toContainText("sk-company");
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

  test("a short name cannot switch provider", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page, "models");
    await page.locator("#al-name").fill("claude");
    await page.locator("#al-target").selectOption("openai/gpt-5");
    await page.getByRole("button", { name: "Add", exact: true }).click();
    await expect(page.getByText("A short name can't switch provider.")).toBeVisible();
  });

  test("the audit log lists refused attempts", async ({ page }) => {
    await fakePlugin(page);
    await openPlugin(page, "audit");
    await expect(page.locator("table")).toContainText("Refused");
    await expect(page.locator("table")).toContainText("Sharing rules changed");
    if (!isPhone(page)) await expect(page.locator("table")).toContainText("via web (group admin)");
  });
});
