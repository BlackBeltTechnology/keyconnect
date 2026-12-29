// L3 on the admin-surfaces mock: every page of the LiteLLM admin plugin (realm admins), the web client's group admin
// pages and the invite join page. Config: admin-mock.config.ts (static server, no stack), desktop light/dark + phone.
// Each test drives one task the way an admin does and checks the outcome, plus the page-wide invariants below, which
// encode bugs found by hand in review: drawers replaying their open animation on every edit, notifications for edits
// the drawer already shows, aria booleans rendered empty, grey "danger" actions, horizontal overflow, axe AA.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { expectHealthRows, expectPanelGaps, expectSavebarClear, settled } from "./admin-invariants";
import { reviewIssueTests } from "./admin-quiet";

const plugin = (page: Page, tab: string) => page.goto(`plugin.html?standalone#${tab}`);
const isPhone = (page: Page) => (page.viewportSize()?.width ?? 1440) < 640;

/** Page-wide invariants, run after every meaningful state. */
async function invariants(page: Page) {
  // no horizontal page overflow
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
  // aria booleans are never empty (a template helper drops `false`)
  const empty = await page.evaluate(() => [...document.querySelectorAll("[aria-expanded], [aria-selected], [aria-pressed]")]
    .filter((e) => ["aria-expanded", "aria-selected", "aria-pressed"].some((a) => e.hasAttribute(a) && !["true", "false"].includes(e.getAttribute(a)!)))
    .map((e) => e.outerHTML.slice(0, 80)));
  expect(empty, "aria booleans must be true or false").toEqual([]);
  // WCAG 2.2 AA
  await settled(page);
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(axe.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`)).toEqual([]);
}

/** Destructive row actions read red. */
async function expectDanger(page: Page, selector: string) {
  const [color, danger] = await page.locator(selector).first().evaluate((el) => {
    const probe = document.createElement("span"); probe.style.color = "var(--danger)"; document.body.append(probe);
    const d = getComputedStyle(probe).color; probe.remove(); return [getComputedStyle(el).color, d];
  });
  expect(color).toBe(danger);
}

/** A drawer edit re-renders in place: the drawer does not replay its open animation and no notification appears. */
async function expectQuietDrawerEdit(page: Page) {
  const running = await page.locator(".drawer").evaluate((d) => d.getAnimations().filter((a) => a.playState === "running").length);
  expect(running, "drawer must not re-animate on an edit").toBe(0);
  await expect(page.locator("#toast-root .toast")).toHaveCount(0);
}

const openPerson = async (page: Page, id: string) => {
  await page.locator(`[data-action="personOpen"][data-id="${id}"]`).click();
  await expect(page.locator(".drawer")).toBeVisible();
  await page.waitForTimeout(350); // let the one open animation finish
};

// ------------------------------------------------------------------------------------- plugin: Models (design D28)
// User review on staging: one flat table of 120 models, short names and prices below it where nobody scrolls.
test.describe("plugin Models (D28)", () => {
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
    for (const [width, height] of [[1440, 900], [375, 812]]) {
      await page.setViewportSize({ width, height });
      await plugin(page, "models");
      await expect(page.locator("[data-kc-count]")).toHaveText("Showing 120 of 120 models");
      await aboveFold(page, '.page-head [data-action="aliasOpen"]');
      await aboveFold(page, '[role="tab"][data-value="short"]');
      await aboveFold(page, "[data-kc-prices]");
      await expect(page.locator("[data-kc-prices]")).toContainText("models.dev");
    }
  });

  test("sections start collapsed, search opens matches, dated versions fold", async ({ page }) => {
    test.slow(); // axe over 90 open rows
    await plugin(page, "models");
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
    await plugin(page, "models");
    await findModel(page, "sonnet-4-5", "anthropic/claude-sonnet-4-5");
    const d = page.locator(".drawer");
    await expect(d).toContainText("200,000 tokens");
    await expect(d).toContainText("64,000 tokens");
    await expect(d).toContainText("$3.00 in, $15.00 out, $0.30 cache read");
    await expect(d.locator(".kv dt", { hasText: "Reasoning" }).locator("xpath=following-sibling::dd[1]")).toHaveText("Yes");
    await expect(d).toContainText("anthropic/claude-sonnet-4-5-20250929");
    await expect(d.locator(".route-list")).toContainText("Claude");
    await expect(d.locator(".route-list")).toContainText("GitHub Copilot");
    await expect(d).toContainText("600 s gateway default");
    await d.locator(".not-editable summary").click();
    for (const t of ["Keys and endpoint", "Retries", "Message and thinking handling", "Rate limits and order", "Prices"]) await expect(d.locator(".not-editable")).toContainText(t);
    await invariants(page);
  });

  test("short name from the model drawer shows on the row", async ({ page }) => {
    await plugin(page, "models");
    await findModel(page, "opus-4-1", "anthropic/claude-opus-4-1");
    await page.locator('.drawer [data-action="aliasOpen"]').click();
    await expect(page.locator("#al-target")).toHaveValue("anthropic/claude-opus-4-1");
    await page.locator("#al-name").fill("opus");
    await page.locator('[data-action="aliasAdd"]').click();
    await expect(page.locator(".drawer")).toContainText("opus");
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
    await invariants(page);
  });

  test("model timeouts: bounds checked, saved quietly, audited", async ({ page }) => {
    await plugin(page, "models");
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
    await expectQuietDrawerEdit(page);
    await invariants(page);
    await page.keyboard.press("Escape");
    await page.locator('.pl-nav [data-value="audit"]').click();
    await expect(page.locator("tbody tr").first()).toContainText("Model settings changed");
  });

  test("route headers are write-only and checked", async ({ page }) => {
    test.slow(); // five refused names, one drawer render each
    await plugin(page, "models");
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
    const secret = "egress-7f2c-91aa-0b3d";
    await page.locator("#hd-name").fill("X-Cost-Center");
    await page.locator("#hd-value").fill(secret);
    await d.locator('[data-action="hdrAdd"]').click();
    await page.locator('[data-action="editSave"]').click();
    await expect(d).toContainText("Saved. Accounts pick it up within a minute.");
    await expect(d.locator('[data-header="X-Cost-Center"]')).toContainText("Set, hidden");
    expect(await page.evaluate((v) => document.documentElement.outerHTML.includes(v), secret), "a header value never reaches the page").toBe(false);
    await expectQuietDrawerEdit(page);
    await invariants(page);
    await page.keyboard.press("Escape");
    await page.locator('.pl-nav [data-value="audit"]').click();
    const row = page.locator("tbody tr").first();
    await expect(row).toContainText("Route settings changed");
    await expect(row).toContainText("X-Cost-Center");
    await expect(row).not.toContainText(secret);
  });

  test("subscription route has no header field", async ({ page }) => {
    await plugin(page, "models");
    await findModel(page, "sonnet-4-5", "anthropic/claude-sonnet-4-5");
    await page.locator('.drawer [data-action="routeOpen"][data-route="anthropic"]').click();
    await expect(page.locator(".drawer")).toContainText("Subscription sign-ins send only what the provider's own app sends.");
    await expect(page.locator("#hd-name")).toHaveCount(0);
    await invariants(page);
  });
});

// ------------------------------------------------------------------------------------------------- plugin: shell
test.describe("plugin shell", () => {
  test("every page opens from the nav and passes the invariants", async ({ page }) => {
    test.slow(); // eight pages, an axe run on each
    for (const [tab, h1] of [["groups", "Groups"], ["models", "Models"], ["pool", "Accounts"], ["people", "People"], ["keys", "Keys"],
      ["requests", "Requests"], ["health", "Health"], ["audit", "Audit log"]]) {
      await plugin(page, "groups");
      await page.locator(`.pl-nav [data-action="tab"][data-value="${tab}"]`).click();
      await expect(page.locator("h1")).toHaveText(h1);
      await expect(page.locator(`.pl-nav [data-value="${tab}"]`)).toHaveAttribute("aria-current", "page");
      await invariants(page);
    }
  });

  test("no tab strip or panel scrolls vertically by itself", async ({ page }) => {
    for (const tab of ["groups", "pool", "people", "audit"]) {
      await plugin(page, tab);
      const scrollers = await page.evaluate(() => [...document.querySelectorAll("body *")].filter((e) => {
        const c = getComputedStyle(e); return (e as HTMLElement).offsetParent && /(auto|scroll)/.test(c.overflowY) && e.scrollHeight > e.clientHeight && e.clientHeight < 120;
      }).map((e) => e.className));
      expect(scrollers, tab).toEqual([]);
    }
  });
});

// ------------------------------------------------------------------------------------------------- plugin: Groups
test.describe("Groups", () => {
  test("tabs switch groups and '+' creates one; duplicate names are refused", async ({ page }) => {
    await plugin(page, "groups");
    const tabs = page.getByRole("tablist", { name: "Groups" }).getByRole("tab");
    await expect(tabs).toHaveText(["platform", "design", "data"]);
    await tabs.nth(1).click();
    await expect(tabs.nth(1)).toHaveAttribute("aria-selected", "true");
    await expect(page.locator(".grp-head h2")).toHaveText("design");

    await page.getByRole("button", { name: "New group" }).click();
    await page.locator("#grp-name").fill("data");
    await page.locator('[data-action="grpSave"]').click();
    await expect(page.getByText("A group named data already exists.")).toBeVisible();
    await page.locator("#grp-name").fill("research");
    await page.locator('[data-action="grpSave"]').click();
    await expect(tabs).toHaveText(["platform", "design", "data", "research"]);
    await expect(page.locator(".grp-head h2")).toHaveText("research");
    await invariants(page);
  });

  test("the Unsaved changes bar never hides the content under it (375/768/1440)", async ({ page }) => {
    await expectSavebarClear(page, () => plugin(page, "groups"), () => page.locator(".chips .chip-toggle").last().click(),
      ".chips", ".settings > section:last-child li");
  });

  test("spare tokens switch: on by default, turning it off confirms that queues end with them (9.2)", async ({ page }) => {
    await plugin(page, "groups");
    const sw = page.getByRole("switch", { name: "Members can move the group's spare tokens in their queue" });
    await expect(sw).toBeChecked();
    await sw.uncheck();
    await expect(page.getByRole("region", { name: "Unsaved changes" })).toBeVisible();
    await page.locator('[data-action="saveRules"]').click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("Every member of platform gets the group's spare tokens back at the end of their queue.");
    await invariants(page);
    await dialog.locator('[data-action="commitRules"]').click();
    await expect(page.getByRole("region", { name: "Unsaved changes" })).toHaveCount(0);
    await expect(sw).not.toBeChecked();
    // turning it on again needs no confirmation
    await sw.check();
    await page.locator('[data-action="saveRules"]').click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(sw).toBeChecked();
  });

  test("rename keeps the group; delete confirms with its effects", async ({ page }) => {
    await plugin(page, "groups");
    await page.locator('[data-action="grpRename"]').click();
    await page.locator("#grp-name").fill("core");
    await page.locator('[data-action="grpSave"]').click();
    await expect(page.locator(".grp-head h2")).toHaveText("core");
    await expect(page.locator(".grp-head")).toContainText("8 members");

    await expectDanger(page, '[data-action="grpDelete"]');
    await page.locator('[data-action="grpDelete"]').click();
    await expect(page.getByRole("dialog")).toContainText("members lose access");
    await invariants(page);
    await page.locator('[data-action="grpDeleteOk"]').click();
    await expect(page.getByRole("tab", { name: "core" })).toHaveCount(0);
  });

  test("sharing limits save after a confirmation; header actions align with the panel", async ({ page }) => {
    await plugin(page, "groups");
    await page.locator("#r-highestLimit").selectOption("60");
    await expect(page.getByRole("region", { name: "Unsaved changes" })).toBeVisible();
    await page.locator('[data-action="saveRules"]').click();
    const confirm = page.locator('[data-action="commitRules"]');
    if (await confirm.count()) await confirm.click();
    await expect(page.getByRole("region", { name: "Unsaved changes" })).toHaveCount(0);
    if (!isPhone(page)) {
      const right = (sel: string) => page.locator(sel).first().evaluate((e) => Math.round(e.getBoundingClientRect().right));
      expect(Math.abs((await right(".grp-detail .settings")) - (await right(".grp-tabs")))).toBeLessThanOrEqual(1);
    }
  });
});

// ------------------------------------------------------------------------------------------------- plugin: Accounts
test.describe("Accounts and providers", () => {
  test("providers start collapsed, flag attention, expand and collapse all", async ({ page }) => {
    await plugin(page, "pool");
    const toggles = page.locator(".prov-toggle");
    const n = await toggles.count();
    expect(n).toBeGreaterThan(3);
    for (let i = 0; i < n; i++) await expect(toggles.nth(i)).toHaveAttribute("aria-expanded", "false");
    await expect(page.locator(".prov-panel .panel-body[hidden]")).toHaveCount(n);
    await expect(page.locator(".prov-head").filter({ hasText: "Claude" }).first()).toContainText("needs attention");
    await invariants(page);

    await page.getByRole("button", { name: "Expand all" }).click();
    for (let i = 0; i < n; i++) await expect(toggles.nth(i)).toHaveAttribute("aria-expanded", "true");
    await invariants(page);
    await page.getByRole("button", { name: "Collapse all" }).click();
    await expect(page.locator(".prov-panel .panel-body[hidden]")).toHaveCount(n);
  });

  test("one provider toggles; focus stays on its toggle", async ({ page }) => {
    await plugin(page, "pool");
    const t = page.locator('.prov-toggle[data-id="anthropic"]');
    await t.click();
    await expect(t).toHaveAttribute("aria-expanded", "true");
    await expect(t).toBeFocused();
    await expect(page.locator("#prov-anthropic-body")).toBeVisible();
  });

  test("Pause is one word, names the provider for screen readers, and confirms", async ({ page }) => {
    await plugin(page, "pool");
    const pause = page.locator('[data-action="provPause"][data-id="chatgpt"]');
    await expect(pause).toHaveText("Pause");
    await expect(pause).toHaveAttribute("aria-label", "Pause ChatGPT");
    await pause.click();
    await expect(page.getByRole("dialog")).toContainText("ChatGPT");
    await page.locator('[data-action="provPauseOk"]').click();
    await expect(page.locator('[data-action="provResume"][data-id="chatgpt"]')).toHaveText("Resume");
  });

  test("clicking anywhere on an account row opens its details", async ({ page }) => {
    await plugin(page, "pool");
    await page.locator('.prov-toggle[data-id="anthropic"]').click();
    await page.locator("#prov-anthropic-body tr.row-link").first().locator("td").nth(2).click();
    await expect(page.locator(".drawer")).toBeVisible();
    await expect(page.locator(".drawer")).toContainText("Claude Max");
    await invariants(page);
  });

  test("a group account names its group and manager; pause, resume and disconnect, no add button (9.10)", async ({ page }) => {
    await plugin(page, "pool");
    await page.getByRole("button", { name: "Expand all" }).click();
    const row = page.locator('[data-action="poolDetail"][data-id="a-design-claude"]');
    await expect(row.locator("small")).toHaveText("Group account · design · managed by Kenji Mori");
    const [cell, status] = await Promise.all([row.boundingBox(), page.locator("tr", { has: row }).locator("td").nth(1).boundingBox()]);
    if ((page.viewportSize()?.width ?? 1440) >= 640) expect(cell!.x + cell!.width).toBeLessThanOrEqual(status!.x);
    await expect(page.locator(".link-cell small", { hasText: "Shared with all groups" })).toHaveCount(2); // the shared providers only (a key, a sign-in)
    await expect(page.locator(".page-head button")).toHaveText(["Add shared provider"]); // connecting one: the web client
    await invariants(page);
    await row.click();
    const drawer = page.locator(".drawer");
    await expect(drawer).toContainText("Group account · design · managed by Kenji Mori");
    await expect(drawer).toContainText("design's spare tokens only");
    await expect(drawer).not.toContainText("Shared with all groups");
    await invariants(page);
    await drawer.getByRole("button", { name: "Pause for everyone" }).click();
    await expect(page.getByRole("dialog")).toContainText("design's group account Design team Claude");
    await page.getByRole("dialog").getByRole("button", { name: "Pause account" }).click();
    await expect(page.locator("#toast-root")).toContainText("design's group admins see");
    await row.click();
    await page.locator(".drawer").getByRole("button", { name: "Resume" }).click();
    await expect(page.locator("#toast-root")).toContainText("Design team Claude routes again.");
    await page.keyboard.press("Escape");
    await row.click();
    await expectDanger(page, '.drawer [data-action="gaDisconnect"]');
    await page.locator(".drawer").getByRole("button", { name: "Disconnect" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Disconnect" }).click();
    await expect(row).toHaveCount(0);
    await invariants(page);
  });

  test("a near-limit bar says so in words, not only in red", async ({ page }) => {
    await plugin(page, "pool");
    await page.getByRole("button", { name: "Expand all" }).click();
    await expect(page.getByText("over the share").first()).toBeVisible();
  });
});

// ------------------------------------------------------------------------------------------------- spacing
// ui-contract.md Invariants "Stacked panels" (user review of the Health page): every page, 375/768/1440, light and dark.
test.describe("spacing between stacked panels and notes", () => {
  test("every plugin page and every My group page keeps the gap tokens", async ({ page }) => {
    test.skip(test.info().project.name !== "desktop-light", "sweeps every width and theme itself");
    test.setTimeout(240_000);
    const tabs = ["groups", "models", "pool", "people", "keys", "requests", "health", "audit"];
    const groupPage = (id: string) => async () => {
      await page.goto("group.html");
      await page.locator(`[data-action="page"][data-value="${id}"]`).dispatchEvent("click");
    };
    await expectPanelGaps(page, [
      ...tabs.map((t) => [t, () => plugin(page, t)] as [string, () => Promise<unknown>]),
      ["pool expanded", async () => { await plugin(page, "pool"); await page.getByRole("button", { name: "Expand all" }).click(); }],
      ["health all open", async () => { await plugin(page, "health"); await page.locator(".checks-ok > summary").click(); }],
      ...["members", "accounts", "order", "sharing", "audit"].map((id) => [`My group ${id}`, groupPage(id)] as [string, () => Promise<unknown>]),
    ]);
  });
});

// ------------------------------------------------------------------------------------------------- plugin: add shared provider
test.describe("add shared provider (mock, design D18)", () => {
  const open = async (page: Page, provider = "") => {
    await plugin(page, "pool");
    await page.getByRole("button", { name: "Add shared provider" }).click();
    const dialog = page.getByRole("dialog");
    if (provider) await dialog.getByRole("button", { name: provider }).click();
    return dialog;
  };

  test("the picker: search, sign-ins and API keys, the whole catalogue, nothing found (D30)", async ({ page }) => {
    const dialog = await open(page);
    await expect(page.locator("#sp-q")).toBeFocused();
    const tiles = (group: string) => dialog.getByRole("region", { name: group }).locator("[data-action=spPick]");
    await expect(tiles("Sign in with an account")).toHaveCount(5);
    await expect(tiles("Use an API key")).toHaveCount(13); // 12 most used + Other
    await invariants(page);
    await dialog.getByRole("button", { name: /^Show all \d+$/ }).click();
    expect(await tiles("Use an API key").count()).toBeGreaterThan(80);
    await page.locator("#sp-q").fill("claude");
    await expect(tiles("Sign in with an account")).toHaveCount(1);
    await page.locator("#sp-q").fill("no such provider");
    await expect(dialog).toContainText('No provider matches "no such provider".');
    await dialog.getByRole("button", { name: "Other (OpenAI-compatible)" }).click();
    await expect(dialog.getByLabel("Base URL")).toBeVisible();
    await invariants(page);
    await dialog.getByRole("button", { name: "Change" }).click(); // back, the search is kept
    await expect(page.locator("#sp-q")).toHaveValue("no such provider");
  });

  test("a sign-in shared with all groups: terms warning, sign-in, listed with who manages it (D30)", async ({ page }) => {
    const dialog = await open(page, "Claude");
    await expect(dialog).toContainText("Check Claude's terms first");
    await expect(page.locator("#sp-key, #sp-budget")).toHaveCount(0);
    await page.locator("#sp-name").fill("Company Claude");
    await invariants(page);
    await dialog.getByRole("button", { name: "Sign in to Claude" }).click();
    await expect(dialog.getByRole("button", { name: "Continue with Claude" })).toBeVisible(); // the app's callback first
    await invariants(page);
    await dialog.getByRole("button", { name: "Paste the address instead" }).click();
    await dialog.getByRole("button", { name: "Connect" }).click();
    await expect(dialog).toContainText("Paste the address first.");
    await page.locator("#signin-url").fill("http://localhost/callback?code=x");
    await dialog.getByRole("button", { name: "Connect" }).click();
    await expect(dialog).toHaveCount(0);
    await page.getByRole("button", { name: "Expand all" }).click();
    await expect(page.locator("tr", { hasText: "Company Claude" })).toContainText("Shared with all groups · managed by Ben Okafor");
  });

  test("sign-in through the desktop app: nothing to paste, the window continues by itself (D32)", async ({ page }) => {
    const dialog = await open(page, "Claude");
    await dialog.getByRole("button", { name: "Sign in to Claude" }).click();
    await dialog.getByRole("button", { name: "Continue with Claude" }).click();
    await expect(dialog.getByRole("status")).toContainText("Finish in your browser");
    await invariants(page);
    await expect(dialog).toHaveCount(0, { timeout: 6000 });
    await page.getByRole("button", { name: "Expand all" }).click();
    await expect(page.locator("main")).toContainText("Claude (shared)");
  });

  test("an expired shared sign-in: said on the page, any realm admin signs in again (D30)", async ({ page }) => {
    await plugin(page, "pool");
    const notice = page.locator(".notice");
    await expect(notice).toContainText("Company ChatGPT is signed out");
    await expect(page.locator("main")).toContainText("Company ChatGPT signed out"); // the collapsed provider says it too
    await expect(page.locator('.pl-nav [data-value="pool"] .nav-count')).toContainText("1");
    await invariants(page);
    await notice.getByRole("button", { name: "Sign in again to Company ChatGPT" }).click();
    await expect(page.getByRole("dialog")).toContainText("KQ7M-4TZP");
    await invariants(page);
    await page.getByRole("dialog").getByRole("button", { name: "Open the sign-in page" }).click();
    await expect(notice).toHaveCount(0);
    await expect(page.locator(".nav-count")).toHaveCount(0);
    await page.getByRole("button", { name: "Expand all" }).click();
    await page.locator('[data-action="poolDetail"][data-id="a-shared-chatgpt"]').click();
    await expect(page.locator(".drawer")).toContainText("renews by itself, last just now");
    const caps = page.locator(".drawer").getByRole("region", { name: "Group caps" });
    expect(await caps.evaluate((e) => e.scrollWidth - e.clientWidth), "caps table fits the drawer").toBeLessThanOrEqual(1);
    await invariants(page);
  });

  test("dismissing the notification keeps the error on the row and in the sidebar; it shows on every page (D30)", async ({ page }) => {
    await plugin(page, "people");
    await page.locator(".notice").getByRole("button", { name: "Show account" }).click();
    await expect(page.locator(".drawer")).toContainText("Company ChatGPT");
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Dismiss" }).click();
    await expect(page.locator(".notice")).toHaveCount(0);
    await expect(page.locator(".nav-count")).toHaveCount(1);
    const row = page.locator("tr", { hasText: "Company ChatGPT" });
    // nothing in the row overlaps
    const over = await row.locator("td").evaluateAll((tds) => tds.filter((t) => t.scrollWidth > t.clientWidth + 1).length);
    expect(over, "a cell's content runs into the next").toBe(0);
    await expect(row).toContainText("Signed out");
    await expect(row.getByRole("button", { name: "Sign in again to Company ChatGPT" })).toBeVisible();
    await invariants(page);
  });

  test("ten signed out at once: still one card, 'Show all' lists exactly those (D30)", async ({ page }) => {
    await page.goto("plugin.html?standalone&signedout=10#people");
    const notice = page.locator(".notice");
    await expect(notice).toHaveCount(1);
    await expect(notice).toContainText("10 shared accounts are signed out");
    await expect(notice.locator("li")).toHaveCount(3);
    expect((await notice.boundingBox())!.height).toBeLessThan(300);
    await expect(page.locator(".nav-count")).toContainText("10");
    await invariants(page);
    await notice.getByRole("button", { name: "Show all 10" }).click();
    await expect(notice).toHaveCount(0);
    await expect(page.locator("main tbody tr", { hasText: "Signed out" })).toHaveCount(10);
    await expect(page.locator("main")).toContainText("10 accounts");
    await invariants(page);
    await page.locator("main").getByRole("button", { name: /^Sign in again to/ }).first().click(); // the code or address step
    await expect(page.getByRole("dialog")).toContainText("Sign in again to");
  });

  test("one more signs out: the same card, newest first; after a dismissal only the new one is shown (D30)", async ({ page }) => {
    const notice = page.locator(".notice");
    await page.clock.install();
    await page.goto("plugin.html?standalone&signedout=10&arrive#people");
    await expect(notice).toContainText("10 shared accounts are signed out");
    await page.locator(".toolbar-row input, main input").first().focus();
    await page.clock.runFor(5100);
    await expect(notice).toHaveCount(1);
    await expect(notice).toContainText("11 shared accounts are signed out");
    await expect(notice.locator("li").first()).toContainText("Company Gemini New");
    await expect(page.locator("main input").first()).toBeFocused(); // never takes the focus
    await page.goto("about:blank");
    await page.goto("plugin.html?standalone&arrive#people");
    await notice.getByRole("button", { name: "Dismiss" }).click();
    await page.clock.runFor(5100);
    await expect(notice).toContainText("Company Gemini is signed out");
    await expect(page.locator(".nav-count")).toContainText("2");
  });

  test("a key for a provider without a known price is listed (Groq)", async ({ page }) => {
    const dialog = await open(page, "Groq");
    await page.locator("#sp-key").fill("gsk-company-91ab");
    await page.getByRole("button", { name: "Check and add" }).click();
    await expect(dialog).toHaveCount(0);
    await page.getByRole("button", { name: "Expand all" }).click();
    await expect(page.locator("main")).toContainText("Groq (shared)");
  });

  test("a Name after the provider, empty = '<Provider> (shared)', shown in the list", async ({ page }) => {
    const dialog = await open(page, "DeepSeek");
    const labels = await dialog.locator(".field > label").allTextContents();
    expect(labels[0].trim()).toBe("Name (optional)");
    await expect(page.locator("#sp-name")).toHaveAttribute("placeholder", "Company DeepSeek key");
    await expect(page.locator("#sp-name")).toHaveAttribute("maxlength", "40");
    await expect(dialog).toContainText("An even split by default. Change it per group later.");
    await invariants(page);
    await page.locator("#sp-key").fill("sk-company-91ab");
    await page.getByRole("button", { name: "Check and add" }).click();
    await expect(dialog).toHaveCount(0);
    await page.getByRole("button", { name: "Expand all" }).click();
    await expect(page.locator("main")).toContainText("DeepSeek (shared)");
  });

  test("a duplicate name is refused with the account-name message", async ({ page }) => {
    const dialog = await open(page, "DeepSeek");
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
    await page.getByRole("button", { name: "Expand all" }).click();
    await expect(page.locator("main")).toContainText("Research DeepSeek key");
  });
});

// ------------------------------------------------------------------------------------------------- plugin: shared caps (8.2a, mock)
// Mocked for the user's approval (task 8.2a, design D18); not built in this change.
test.describe("shared provider caps (mock, task 8.2a)", () => {
  const openShared = async (page: Page) => {
    await plugin(page, "pool");
    await page.getByRole("button", { name: "Expand all" }).click();
    await page.locator('[data-action="poolDetail"][data-id="a-shared-deepseek"]').click();
    await expect(page.locator(".drawer")).toBeVisible();
    await page.waitForTimeout(350); // let the one open animation finish
  };
  const bar = (page: Page) => page.locator(".drawer").getByRole("region", { name: "Unsaved changes" });

  test("one row per group with its cap and spend; the even split by default", async ({ page }) => {
    await openShared(page);
    const caps = page.locator(".drawer").getByRole("region", { name: "Group caps" });
    await expect(caps.locator("tbody tr")).toHaveCount(3);
    for (const g of ["platform", "design", "data"]) await expect(page.locator(`#cap-${g}`)).toHaveValue("33.33");
    await expect(caps).toContainText("$38.20");
    await expect(page.locator(".drawer")).toContainText("Even split: each group may use 33.33% ($66.66) a week.");
    await expect(page.getByRole("button", { name: "Reset to even split" })).toHaveCount(0);
    await expect(bar(page)).toHaveCount(0);
    await invariants(page);
  });

  test("changing a cap shows the Unsaved changes bar; Save keeps it, quietly; Reset to even split goes back", async ({ page }) => {
    await openShared(page);
    await page.locator("#cap-platform").fill("");
    await page.locator("#cap-platform").pressSequentially("50");
    await expect(page.locator("#cap-platform")).toHaveValue("50");
    await expect(bar(page)).toContainText("Unsaved changes to the group caps");
    await expect(page.locator(".drawer")).toContainText("$100 a week");
    await expectQuietDrawerEdit(page);
    await invariants(page);
    await bar(page).getByRole("button", { name: "Save", exact: true }).click();
    await expect(bar(page)).toHaveCount(0);
    await expectQuietDrawerEdit(page);
    await expect(page.locator(".drawer")).not.toContainText("Even split");
    // saved: reopening shows it
    await page.keyboard.press("Escape");
    await page.locator('[data-action="poolDetail"][data-id="a-shared-deepseek"]').click();
    await expect(page.locator("#cap-platform")).toHaveValue("50");
    await page.getByRole("button", { name: "Reset to even split" }).click();
    await expect(page.locator("#cap-platform")).toHaveValue("33.33");
    await bar(page).getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.locator(".drawer")).toContainText("Even split: each group may use 33.33% ($66.66) a week.");
    await expect(page.getByRole("button", { name: "Reset to even split" })).toHaveCount(0);
    await plugin(page, "audit");
    await expect(page.locator("main")).toContainText("Shared caps changed");
  });

  test("a cap can't go below what the group spent this week, explained inline; Discard restores", async ({ page }) => {
    await openShared(page);
    await page.locator("#cap-platform").fill("10");
    await expect(page.locator("#cap-platform")).toHaveAttribute("aria-invalid", "true");
    await expect(page.locator("#cap-platform-err")).toHaveText("platform has spent $38.20 this week, so its cap can't go below 20% ($40).");
    await expect(bar(page).getByRole("button", { name: "Save", exact: true })).toBeDisabled();
    await invariants(page);
    await bar(page).getByRole("button", { name: "Discard" }).click();
    await expect(page.locator("#cap-platform")).toHaveValue("33.33");
    await expect(bar(page)).toHaveCount(0);
  });

  test("the Unsaved changes bar never hides a cap (375/768/1440)", async ({ page }) => {
    await expectSavebarClear(page, () => openShared(page), () => page.locator("#cap-data").fill("40"),
      "#cap-data", ".drawer [aria-label='Group caps'] tbody tr", ".drawer-body");
  });
});

// ------------------------------------------------------------------------------------------------- plugin: People
test.describe("People", () => {
  test("lists members only, no waiting list; search narrows", async ({ page }) => {
    await plugin(page, "people");
    await expect(page.getByText(/waiting for a group/i)).toHaveCount(0);
    await expect(page.getByText("No group")).toHaveCount(0);
    await page.locator("#pp-q").fill("design");
    await expect(page.locator("tbody tr")).toHaveCount(2);
    await invariants(page);
  });

  test("clicking anywhere on a row opens the person", async ({ page }) => {
    await plugin(page, "people");
    await page.locator("tr.row-link").nth(2).locator("td").last().click();
    await expect(page.locator(".drawer h2, #drawer-title").first()).toHaveText("Bob Lindqvist");
  });

  test("ask-in groups: '+' adds any number, tags remove; drawer stays put, no notifications", async ({ page }) => {
    await plugin(page, "people");
    await openPerson(page, "u-ana");
    const tags = page.locator('[data-tagset="ask"] .tag');
    const plus = page.locator('[data-action="pdMenu"][data-menu="ask"]');
    await expect(tags).toHaveCount(0);

    await plus.click();
    await expect(page.getByRole("menu", { name: "Groups to ask in" })).toBeVisible();
    await page.getByRole("menuitem", { name: "design" }).click();
    await expectQuietDrawerEdit(page);
    await expect(tags).toHaveText(["design"]);
    await expect(plus).toBeFocused();

    await plus.click();
    await page.getByRole("menuitem", { name: "data" }).click();
    await expectQuietDrawerEdit(page);
    await expect(tags).toHaveText(["design", "data"]);
    await expect(plus).toHaveCount(0); // every other group added

    await page.getByRole("button", { name: "Remove design" }).click();
    await expectQuietDrawerEdit(page);
    await expect(tags).toHaveText(["data"]);
    await invariants(page);
  });

  // User review: no role checkboxes. Roles use the same tag row as "Can also ask in".
  test("roles: tags with '-' and '+', realm admin covers group admin", async ({ page }) => {
    await plugin(page, "people");
    await openPerson(page, "u-ana");
    const tags = page.locator('[data-tagset="role"] .tag');
    await expect(page.locator('.pd-rows input[type="checkbox"]')).toHaveCount(0);
    // both + buttons carry their text (sign-off fix): "Add group" and "Add role", also next to existing tags
    await expect(page.locator('[data-action="pdMenu"][data-menu="ask"]')).toHaveText("Add group");
    await expect(page.locator('[data-action="pdMenu"][data-menu="role"]')).toHaveText("Add role");
    await expect(tags).toHaveText(["Group admin of platform"]);
    await page.getByRole("button", { name: "Add role" }).click();
    const menu = page.getByRole("menu", { name: "Roles to give" });
    await expect(menu.getByRole("menuitem")).toHaveText(["Realm admin"]);
    await menu.getByRole("menuitem", { name: "Realm admin" }).click();
    await expectQuietDrawerEdit(page);
    await expect(tags).toHaveText(["Realm admin"]); // group admin is covered, not shown
    await expect(page.getByRole("button", { name: "Add role" })).toHaveCount(0); // nothing left to give
    await expect(page.getByRole("button", { name: "Remove Realm admin" })).toBeFocused();

    // Ben is still a realm admin, so Ana's can go; group admin of platform is offered again
    await page.getByRole("button", { name: "Remove Realm admin" }).click();
    await expectQuietDrawerEdit(page);
    await expect(tags).toHaveCount(0);
    await expect(page.locator('[data-tagset="role"]')).toContainText("Member");
    await page.getByRole("button", { name: "Add role" }).click();
    await expect(page.getByRole("menu", { name: "Roles to give" }).getByRole("menuitem")).toHaveText(["Realm admin", "Group admin of platform"]);
    await page.getByRole("menuitem", { name: "Group admin of platform" }).click();
    await expect(tags).toHaveText(["Group admin of platform"]);
    await invariants(page);
    await page.keyboard.press("Escape");
    await page.locator('.pl-nav [data-value="audit"]').click();
    await expect(page.locator("tbody tr").nth(0)).toContainText("Role granted");
    await expect(page.locator("tbody tr").nth(1)).toContainText("Role removed");
  });

  test("roles: keyboard menu, Escape closes it before the drawer, 44px targets on phones", async ({ page }) => {
    await plugin(page, "people");
    await openPerson(page, "u-bob");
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
    await plugin(page, "people");
    await openPerson(page, "u-ben");
    await page.getByRole("button", { name: "Remove Realm admin" }).click();
    await expect(page.locator(".drawer").getByText("Appoint another realm admin first.")).toBeVisible();
    await expect(page.locator('[data-tagset="role"] .tag')).toHaveText(["Realm admin"]);
    await expectQuietDrawerEdit(page); // said in the drawer, not as a notification
    await invariants(page);
  });

  test("moving the home group confirms its effects and returns to the drawer", async ({ page }) => {
    await plugin(page, "people");
    await openPerson(page, "u-ana");
    await expect(page.locator("#pd-home option")).not.toContainText(["No group"]);
    await page.locator("#pd-home").selectOption("data");
    const dialog = page.getByRole("dialog").filter({ hasText: "Move Ana Kovacs to data?" });
    await expect(dialog).toContainText("they stop being group admin of platform");
    await page.locator('[data-action="pdHomeOk"]').click();
    await expectQuietDrawerEdit(page);
    await expect(page.locator("#pd-home")).toHaveValue("data");
  });

  test("suspend confirms, restore is immediate", async ({ page }) => {
    await plugin(page, "people");
    await openPerson(page, "u-bob");
    await expectDanger(page, '[data-action="pdSuspend"]');
    await page.locator('[data-action="pdSuspend"]').click();
    await expect(page.getByRole("dialog")).toContainText("signed out");
    await page.locator('[data-action="pdSuspendOk"]').click();
    await expectQuietDrawerEdit(page);
    await page.locator('[data-action="pdRestore"]').click();
    await expectQuietDrawerEdit(page);
    await expect(page.locator('[data-action="pdSuspend"]')).toBeVisible();
  });
});

// ------------------------------------------------------------------------------------------------- plugin: first run + add people
test.describe("first run and adding people", () => {
  test("a fresh install asks for the first group, puts the admin in it, then opens People", async ({ page }) => {
    await page.goto("plugin.html?standalone&first#groups");
    await expect(page.locator("h1")).toHaveText("Welcome to KeyConnect");
    await invariants(page);
    await page.getByRole("button", { name: "Create group" }).click();
    await expect(page.getByText("Use 2 to 31 letters")).toBeVisible();
    await page.locator("#fr-name").fill("Team");
    await page.getByRole("button", { name: "Create group" }).click();
    await expect(page.locator("h1")).toHaveText("People");
    await expect(page.locator("tbody tr")).toHaveCount(1);
    await expect(page.locator("tbody tr").first()).toContainText("team");
    await expect(page.getByRole("button", { name: "Add people" })).toBeFocused();
    await expect(page.locator("#toast-root .toast")).toHaveCount(0);
  });

  test("one person: email + temporary password, shown once; refuses a taken email", async ({ page }) => {
    await plugin(page, "people");
    await page.getByRole("button", { name: "Add people" }).click();
    await page.getByRole("button", { name: "Add person" }).click();
    await expect(page.getByText("Enter their name.")).toBeVisible();
    await page.locator("#ad-name").fill("Ana Again");
    await page.locator("#ad-email").fill("ana.kovacs@northwind.dev");
    await page.getByRole("button", { name: "Add person" }).click();
    await expect(page.getByText("Someone with this email is already in KeyConnect.")).toBeVisible();
    await page.locator("#ad-name").fill("Nina Berg");
    await page.locator("#ad-email").fill("Nina.Berg@northwind.dev");
    await page.locator("#ad-group").selectOption("design");
    await page.getByRole("button", { name: "Add person" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("Nina Berg was added to design");
    await expect(dialog.locator(".secret")).toBeVisible();
    await invariants(page);
    await dialog.getByRole("button", { name: "Done" }).click();
    await expect(page.locator("tbody")).toContainText("nina.berg@northwind.dev");
  });

  test("invite link: pick the group, limits, link shown once", async ({ page }) => {
    await plugin(page, "people");
    await page.getByRole("button", { name: "Add people" }).click();
    await page.getByRole("radio", { name: /Invite link/ }).check();
    await expect(page.locator("#ad-name")).toHaveCount(0);
    await page.locator("#ad-group").selectOption("data");
    // one rule for realm and group admins (group-administration "Group admin creates invite links"): lifetime up to
    // the realm maximum (7 days in the mock), uses 1/5/10/25/50/no limit
    const opts = (id: string) => page.locator(`#${id} option`).allTextContents();
    expect(await opts("ad-days")).toEqual(["1 hour", "1 day", "7 days"]);
    expect(await opts("ad-uses")).toEqual(["1 person", "5 people", "10 people", "25 people", "50 people", "No limit"]);
    await expect(page.getByText("Your settings allow at most 7 days.")).toBeVisible();
    await page.locator("#ad-uses").selectOption("50");
    await page.getByRole("button", { name: "Create link" }).click();
    await expect(page.getByRole("dialog")).toContainText("join data until it expires or 50 people have used it");
    await invariants(page);
  });

  test("a lost password: a new temporary one from the person drawer, in place", async ({ page }) => {
    await plugin(page, "people");
    await openPerson(page, "u-bob");
    await page.getByRole("button", { name: "Set a temporary password" }).click();
    await expectQuietDrawerEdit(page);
    await expect(page.locator(".drawer .secret")).toBeVisible();
    await invariants(page);
  });
});

// ------------------------------------------------------------------------------------------------- plugin: the rest
test.describe("Keys, Models, Requests, Health, Audit", () => {
  test("Keys: Revoke is red and confirms", async ({ page }) => {
    await plugin(page, "keys");
    await expectDanger(page, '[data-action="keyRevoke"]');
    const before = await page.locator("tbody tr").count();
    await page.locator('[data-action="keyRevoke"]').first().click();
    await page.locator('[data-action="keyRevokeOk"]').click();
    await expect(page.locator("tbody tr")).toHaveCount(before - 1);
    await invariants(page);
  });

  test("Requests: one summary line, filter by kind", async ({ page }) => {
    await plugin(page, "requests");
    await expect(page.locator(".summary-line")).toContainText("lost without an answer");
    await page.locator("#rq-kind").selectOption("refused");
    for (const r of await page.locator("tbody tr").all()) await expect(r).toContainText("Refused");
    await invariants(page);
  });

  test("Health: issues first, healthy checks folded", async ({ page }) => {
    await plugin(page, "health");
    await expect(page.locator('[aria-label="Checks that need attention"] .check')).toHaveCount(2);
    const ok = page.locator(".checks-ok");
    await expect(ok).not.toHaveAttribute("open", "");
    await expectHealthRows(page);
    await ok.locator(":scope > summary").click();
    await expect(ok.locator(".check").first()).toBeVisible();
    await expectHealthRows(page);
    await invariants(page);
  });

  test("Audit: newest first, filters narrow", async ({ page }) => {
    await plugin(page, "audit");
    const firstCells = await page.locator("tbody tr td:first-child").allInnerTexts();
    const mon = firstCells.filter((t) => t.startsWith("Mon ")).map((t) => t.slice(4));
    expect(mon).toEqual([...mon].sort().reverse());
    await page.locator("#a-outcome").selectOption("refused");
    for (const r of await page.locator("tbody tr").all()) await expect(r).toContainText("Refused");
    await invariants(page);
  });
});

// ------------------------------------------------------------------------------------------------- phone layouts
test.describe("phone layouts", () => {
  test.skip(({ viewport }) => (viewport?.width ?? 1440) >= 640, "phone only");
  test("tables restack into label/value rows, filters fill the width", async ({ page }) => {
    for (const tab of ["people", "keys", "audit"]) {
      await plugin(page, tab);
      const wraps = await page.locator(".table-wrap").evaluateAll((els) => els.map((e) => e.scrollWidth - e.clientWidth));
      expect(Math.max(...wraps), `${tab} table must not scroll sideways`).toBeLessThanOrEqual(1);
      const search = page.locator(".toolbar-row .field:has(.input)").first();
      const [fw, rw] = await search.evaluate((f) => [f.getBoundingClientRect().width, f.parentElement!.getBoundingClientRect().width]);
      expect(fw).toBeGreaterThan(rw - 2);
      await invariants(page);
    }
  });
});

// ------------------------------------------------------------------------------------------------- group admin (web)
test.describe("group admin pages", () => {
  test("members: plain members carry no role badge; only removable rows show a red Remove", async ({ page }) => {
    await page.goto("group.html");
    await expect(page.locator("h1")).toHaveText("Members of platform");
    await expect(page.locator("tbody").first().getByText("Member", { exact: true })).toHaveCount(0);
    await expectDanger(page, '[data-action="removeMember"]');
    await invariants(page);
  });

  test("stacked rows label cells in plain words, never markup or empty labels", async ({ page }) => {
    await page.goto("group.html");
    for (const id of ["members", "sharing", "audit"]) {
      if (isPhone(page)) await page.locator('[data-action="toggleNav"]').click();
      await page.locator(`[data-action="page"][data-value="${id}"]`).click();
      const labels = await page.locator("td[data-label]").evaluateAll((els) => els.map((e) => e.getAttribute("data-label")!));
      expect(labels.filter((l) => /[<>"=]/.test(l)), id).toEqual([]);
      if (isPhone(page)) {
        const emptyShown = await page.locator("td[data-label]").evaluateAll((els) => els.filter((e) => !e.textContent!.trim() && getComputedStyle(e).display !== "none").length);
        expect(emptyShown, `${id}: empty cells must not show a bare label`).toBe(0);
      }
    }
  });

  test("audit rows read in words, not ids or sort keys", async ({ page }) => {
    await page.goto("group.html");
    if (isPhone(page)) await page.locator('[data-action="toggleNav"]').click();
    await page.locator('[data-action="page"][data-value="audit"]').click();
    await expect(page.locator("main")).not.toContainText(/\bil-[a-z0-9]+|\bheadroom\b|\breset\b,/);
  });

  test("Add person sends an email invite with a personal link", async ({ page }) => {
    await page.goto("group.html");
    await page.locator('[data-action="addPerson"]').click();
    await page.locator("#add-email").fill("new.person@northwind.dev");
    await page.locator('[data-action="addLookup"]').click();
    await expect(page.getByRole("dialog")).toContainText("Invite new.person@northwind.dev to platform?");
    await page.locator('[data-action="createUser"]').click();
    await expect(page.getByRole("dialog")).toContainText("Invite sent");
    await invariants(page);
  });

  test("invite links: create one, revoke it (red)", async ({ page }) => {
    await page.goto("group.html");
    await page.locator('[data-action="linkNew"]').click();
    // same options as the realm admin's "Add people" (one rule)
    const opts = (id: string) => page.locator(`#${id} option`).allTextContents();
    expect(await opts("ln-days")).toEqual(["1 hour", "1 day", "7 days"]);
    expect(await opts("ln-uses")).toEqual(["1 person", "5 people", "10 people", "25 people", "50 people", "No limit"]);
    await page.locator('[data-action="linkCreate"]').click();
    await page.locator('[data-action="close-overlay"]').last().click();
    await expectDanger(page, '[data-action="linkRevoke"]');
    await page.locator('[data-action="linkRevoke"]').first().click();
    await expect(page.getByText("Revoked").first()).toBeVisible();
  });

  test("every group admin page opens", async ({ page }) => {
    await page.goto("group.html");
    for (const [id, h] of [["order", /order/i], ["sharing", /shar/i], ["audit", /audit/i], ["members", /Members/]] as const) {
      if (isPhone(page)) await page.locator('[data-action="toggleNav"]').click(); // picking a page closes the menu
      await page.locator(`[data-action="page"][data-value="${id}"]`).click();
      await expect(page.locator("h1")).toHaveText(h);
      await invariants(page);
    }
  });

  test("invitation card: readable text, Join and No thanks, then joined", async ({ page }) => {
    await page.goto("group.html");
    await page.locator('[data-action="viewer"][data-value="tomas"]').evaluate((b: HTMLElement) => b.click());
    const card = page.getByRole("region", { name: "Invitation" });
    const textW = await card.locator(".grow").evaluate((e) => e.getBoundingClientRect().width);
    expect(textW, "invite text must not squeeze into a narrow column").toBeGreaterThan(Math.min(280, (page.viewportSize()!.width) - 80));
    await invariants(page);
    await card.getByRole("button", { name: "Join platform" }).click();
    await expect(page.getByText("You joined platform as an ask-only member")).toBeVisible();
  });

  test("dialog steps and validation re-render in place: no replayed animation", async ({ page }) => {
    await page.goto("group.html");
    await page.locator('[data-action="addPerson"]').click();
    await page.waitForTimeout(350); // the one open animation
    await page.locator('[data-action="addLookup"]').click(); // empty email → inline error
    await expect(page.getByRole("dialog")).toContainText("Enter an email like");
    await page.locator("#add-email").fill("sofia.brandt@northwind.dev");
    await page.locator('[data-action="addLookup"]').click(); // next step
    await expect(page.getByRole("dialog")).toContainText("Invite Sofia Brandt?");
    const running = await page.locator("#overlay-root .modal, #overlay-root .overlay").evaluateAll((els) => els.flatMap((d) => d.getAnimations().filter((a) => a.playState === "running")).length);
    expect(running, "dialog must not re-animate between steps").toBe(0);
    await expect(page.locator("#toast-root .toast")).toHaveCount(0);
  });

  test("edits that are already visible raise no notification", async ({ page }) => {
    await page.goto("group.html");
    await page.locator('[data-action="withdraw"]').first().click();
    await page.locator('[data-action="linkRevoke"]').first().click();
    await expect(page.locator("#toast-root .toast")).toHaveCount(0);
    if (isPhone(page)) await page.locator('[data-action="toggleNav"]').click();
    await page.locator('[data-action="page"][data-value="sharing"]').click();
    await page.locator("#def-limit").selectOption("50");
    await expect(page.locator("#toast-root .toast")).toHaveCount(0);
    if (isPhone(page)) await page.locator('[data-action="toggleNav"]').click();
    await page.locator('[data-action="page"][data-value="order"]').click();
    await page.locator("#go-s-room").evaluate((e: HTMLElement) => e.click());
    await page.locator('[data-action="saveOrder"]').click();
    await expect(page.getByText("Saved. Used for the next new conversation.")).toBeVisible();
    await expect(page.locator("#toast-root .toast")).toHaveCount(0);
  });

  test("audit entries made here use words, not link ids or bare numbers", async ({ page }) => {
    await page.goto("group.html");
    await page.locator('[data-action="linkNew"]').click();
    await page.locator('[data-action="linkCreate"]').click();
    await page.locator('[data-action="close-overlay"]').last().click();
    if (isPhone(page)) await page.locator('[data-action="toggleNav"]').click();
    await page.locator('[data-action="page"][data-value="audit"]').click();
    const first = page.locator("tbody tr").first();
    await expect(first).toContainText("Invite link created");
    await expect(first).not.toContainText(/\bil-/);
    await expect(first).toContainText(/up to 10 people/);
  });

  test("default limit is a short select, not a full-width bar", async ({ page }) => {
    await page.goto("group.html");
    if (isPhone(page)) await page.locator('[data-action="toggleNav"]').click();
    await page.locator('[data-action="page"][data-value="sharing"]').click();
    const w = await page.locator("#def-limit").evaluate((e) => e.getBoundingClientRect().width);
    expect(w).toBeLessThan(200);
  });

  test("phone: row actions keep the text its width and are full touch size; dialogs keep their buttons in view", async ({ page }) => {
    test.skip(!isPhone(page), "phone only");
    await page.goto("group.html");
    const kenji = page.locator("tbody tr", { hasText: "Kenji Mori" });
    const text = (await kenji.locator("td").first().boundingBox())!;
    const action = (await kenji.locator('[data-action="removeMember"]').boundingBox())!;
    expect(action.y, "the action sits under the text, not beside it").toBeGreaterThanOrEqual(text.y + text.height - 1);
    for (const sel of ['[data-action="removeMember"]', '[data-action="withdraw"]', '[data-action="linkRevoke"]']) {
      expect((await page.locator(sel).first().boundingBox())!.height, sel).toBeGreaterThanOrEqual(44);
    }
    await page.locator('[data-action="addPerson"]').click();
    await page.locator("#add-email").fill("new.person@northwind.dev");
    await page.locator('[data-action="addLookup"]').click();
    await page.locator('[data-action="createUser"]').click();
    const done = await page.locator('.modal [data-action="close-overlay"]', { hasText: "Done" }).boundingBox();
    expect(done!.y + done!.height, "Done must be on screen").toBeLessThanOrEqual(page.viewportSize()!.height);
  });

  test("an email in the invite dialog is never broken mid-word", async ({ page }) => {
    await page.goto("group.html");
    await page.locator('[data-action="addPerson"]').click();
    await page.locator("#add-email").fill("sofia.brandt@northwind.dev");
    await page.locator('[data-action="addLookup"]').click();
    const lines = await page.locator(".kv dd").first().evaluate((e) => Math.round(e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight)));
    expect(lines).toBe(1);
  });

  test("the mock switcher opens inside the screen and offers both views", async ({ page }) => {
    await page.goto("group.html");
    await page.locator(".mock-top").focus();
    const r = await page.locator(".mock-top").boundingBox();
    expect(r!.x).toBeGreaterThanOrEqual(0);
    expect(r!.x + r!.width).toBeLessThanOrEqual(page.viewportSize()!.width);
    for (const b of await page.locator('.mock-top [data-action="viewer"]').all()) {
      const bb = (await b.boundingBox())!;
      expect(bb.x + bb.width).toBeLessThanOrEqual(page.viewportSize()!.width);
    }
  });

  test("custom sort builder: option buttons stay on one line", async ({ page }) => {
    await page.goto("group.html");
    if (isPhone(page)) await page.locator('[data-action="toggleNav"]').click();
    await page.locator('[data-action="page"][data-value="order"]').click();
    await page.locator("#go-s-custom").evaluate((e: HTMLElement) => e.click());
    for (const b of await page.locator(".oe-custom .opts .segmented button").all()) expect((await b.boundingBox())!.height).toBeLessThan(44);
    await invariants(page);
  });

  test("the preview speaks plainly: no status codes", async ({ page }) => {
    await page.goto("group.html");
    if (isPhone(page)) await page.locator('[data-action="toggleNav"]').click();
    await page.locator('[data-action="page"][data-value="order"]').click();
    await expect(page.locator("main")).not.toContainText(/\b429\b/);
  });

  test("top bar stays one row on every page", async ({ page }) => {
    await page.goto("group.html");
    for (const id of ["members", "order", "sharing", "audit"]) {
      if (isPhone(page)) await page.locator('[data-action="toggleNav"]').click();
      await page.locator(`[data-action="page"][data-value="${id}"]`).click();
      const lines = await page.locator(".topbar .crumbs strong, .topbar .demo-bar").evaluateAll((els) =>
        els.map((e) => Math.round(e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight || "20"))));
      expect(Math.max(...lines), id).toBeLessThanOrEqual(1);
    }
  });

  test("the mock switcher never covers a row action", async ({ page }) => {
    await page.goto("group.html");
    const covered = await page.evaluate(() => {
      const panel = document.querySelector(".mock-top, .mock-float")!.getBoundingClientRect();
      return [...document.querySelectorAll("td .btn")].filter((b) => { const r = b.getBoundingClientRect();
        return r.bottom > panel.top && r.top < panel.bottom && r.right > panel.left && r.left < panel.right; }).length;
    });
    expect(covered).toBe(0);
  });
});

// ------------------------------------------------------------------------------------------------- group accounts (9.10, mock)
test.describe("group accounts (mock, task 9.10)", () => {
  const openAccounts = async (page: Page) => {
    await page.goto("group.html");
    if (isPhone(page)) await page.locator('[data-action="toggleNav"]').click();
    await page.locator('[data-action="page"][data-value="accounts"]').click();
    await expect(page.locator("h1")).toHaveText("Group accounts");
  };

  test("list: status, limit, Managed by; Sign in again comes first; Disconnect is red", async ({ page }) => {
    await openAccounts(page);
    const first = page.locator("tbody tr").first();
    await expect(first).toContainText("Team Claude");
    await expect(first.locator("td").last().locator("button").first()).toHaveText("Sign in again");
    await expect(page.locator("main")).toContainText("Managed by");
    await expectDanger(page, '[data-action="gaDisconnect"]');
    await invariants(page);
  });

  test("actions line up: Rename sits at the same x in every row (review fix)", async ({ page }) => {
    await openAccounts(page);
    const xs = await page.locator('[data-action="gaRename"]').evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().x)));
    expect(xs.length).toBeGreaterThan(1);
    expect(new Set(xs).size, `Rename x per row: ${xs}`).toBe(1);
  });

  test("the note under the table keeps the panel-to-text spacing (review fix)", async ({ page }) => {
    await openAccounts(page);
    const gap = await page.locator("main p.faint").last().evaluate((p) => p.getBoundingClientRect().top - p.previousElementSibling!.getBoundingClientRect().bottom);
    const token = await page.evaluate(() => { const d = document.createElement("div"); d.style.height = "var(--space-4)"; document.body.append(d); const h = d.getBoundingClientRect().height; d.remove(); return h; });
    expect(Math.round(gap)).toBeGreaterThanOrEqual(Math.round(token));
  });

  test("connect an API key: saved on its own, 100% by default, audited in words", async ({ page }) => {
    await openAccounts(page);
    await page.locator('[data-action="gaConnect"]').click();
    await page.locator("#ga-name").fill("Team Mistral key");
    await page.locator('[data-action="gaNext"]').click();
    await expect(page.getByRole("dialog")).toContainText("Paste the API key");
    await page.locator("#ga-key").fill("sk-test-not-a-real-key");
    await page.locator('[data-action="gaNext"]').click();
    await expect(page.getByRole("dialog")).toContainText("Team Mistral key is connected");
    await page.getByRole("dialog").getByRole("button", { name: "Done" }).click();
    await expect(page.locator("tbody tr", { hasText: "Team Mistral key" }).locator("select")).toHaveValue("100");
    await expect(page.locator("#toast-root .toast")).toHaveCount(0);
  });

  test("subscription login: the provider-terms warning first, then paste the address", async ({ page }) => {
    await openAccounts(page);
    await page.locator('[data-action="gaConnect"]').click();
    await page.locator("#ga-provider").selectOption("anthropic");
    await page.locator('[data-action="gaNext"]').click();
    await expect(page.getByRole("dialog")).toContainText("A personal plan used by a whole group may break Claude's terms and get the plan blocked.");
    await expect(page.getByRole("dialog").getByRole("button", { name: "Cancel" })).toBeVisible();
    await page.locator('[data-action="gaTermsOk"]').click();
    await page.getByRole("dialog").getByRole("button", { name: "Paste the address instead" }).click();
    await expect(page.getByLabel("Address of the last page")).toBeFocused();
    await page.locator('[data-action="gaPasteOk"]').click();
    await expect(page.getByRole("dialog")).toContainText("Paste the whole address");
    await page.locator("#signin-url").fill("http://localhost/callback?code=abc&state=xyz");
    await page.locator('[data-action="gaPasteOk"]').click();
    await expect(page.getByRole("dialog")).toContainText("is connected");
    await invariants(page);
  });

  test("device code login for a provider that has one; sign in again clears Needs sign-in", async ({ page }) => {
    await openAccounts(page);
    await page.locator('[data-action="gaConnect"]').click();
    await page.locator("#ga-provider").selectOption("copilot");
    await page.locator('[data-action="gaNext"]').click();
    await page.locator('[data-action="gaTermsOk"]').click();
    await expect(page.getByRole("dialog").locator("code")).toHaveText("KQ7M-4TZP");
    await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
    await page.locator('[data-action="gaRelogin"]').click();
    await page.getByRole("dialog").getByRole("button", { name: "Paste the address instead" }).click();
    await page.locator("#signin-url").fill("http://localhost/callback?code=abc");
    await page.locator('[data-action="gaPasteOk"]').click();
    await page.getByRole("dialog").getByRole("button", { name: "Done" }).click();
    await expect(page.locator("tbody tr", { hasText: "Team Claude" })).not.toContainText("Needs sign-in");
  });

  test("limit, pause and rename save on their own without a notification", async ({ page }) => {
    await openAccounts(page);
    const row = page.locator("tbody tr", { hasText: "Team OpenAI key" });
    await row.locator("select").selectOption("80");
    await row.locator('[data-action="gaPause"]').click();
    await expect(page.locator("tbody tr", { hasText: "Team OpenAI key" })).toContainText("Paused");
    await expect(page.locator("#toast-root .toast")).toHaveCount(0);
    if (isPhone(page)) await page.locator('[data-action="toggleNav"]').click();
    await page.locator('[data-action="page"][data-value="audit"]').click();
    await expect(page.locator("tbody tr").first()).toContainText("Group account paused");
  });
});

// ------------------------------------------------------------------------------------------------- join page
test.describe("join page", () => {
  test("signed in: who you are, one Join button, then joined", async ({ page }) => {
    await page.goto("join.html");
    await expect(page.locator("h1")).toHaveText("Ana Kovacs invited you to the platform group");
    await expect(page.locator(".join-who")).toContainText("lea.roth@northwind.dev");
    const join = page.getByRole("button", { name: "Join platform" });
    expect((await join.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    await invariants(page);
    await join.click();
    await expect(page.getByText("You joined platform")).toBeVisible();
  });

  test("every state's main button is the same full-width, touch-size button", async ({ page }) => {
    for (const who of ["signedIn", "signedOut", "new"]) {
      await page.goto("join.html");
      await page.locator(".mock-float").focus();
      await page.locator(`[data-action="who"][data-value="${who}"]`).click();
      const b = (await page.locator(".login-card .btn-primary").boundingBox())!;
      const card = (await page.locator(".login-card .panel-body").boundingBox())!;
      expect(b.height, who).toBeGreaterThanOrEqual(44);
      expect(b.width, who).toBeGreaterThan(card.width - 48);
    }
  });

  test("new person and bad link states", async ({ page }) => {
    for (const [who, text] of [["new", "Create an account"], ["bad", "invalid or has expired"], ["signedOut", "Sign in to join"]] as const) {
      await page.goto("join.html");
      await page.locator(".mock-float").focus();
      await page.locator(`[data-action="who"][data-value="${who}"]`).click();
      await expect(page.getByText(text).first()).toBeVisible();
      await invariants(page);
    }
  });
});

test.describe("nested surfaces", () => {
  test("an open health check's header and detail card stay distinct on hover", async ({ page }) => {
    await plugin(page, "health");
    const check = page.locator("details.check").first();
    if (!(await check.evaluate((d) => (d as HTMLDetailsElement).open))) await check.locator("> summary").click();
    await page.mouse.move(0, 0);
    await check.locator("> summary").hover();
    const [summaryBg, bodyBg, bodyBorder] = await check.evaluate((d) => {
      const s = getComputedStyle(d.querySelector(":scope > summary")!);
      const b = getComputedStyle(d.querySelector(":scope > .check-body")!);
      return [s.backgroundColor, b.backgroundColor, parseFloat(b.borderTopWidth)];
    });
    expect(summaryBg !== bodyBg || bodyBorder >= 1, "hovered summary and detail card must not meld").toBe(true);
    expect(bodyBorder).toBeGreaterThanOrEqual(1);
  });
});

// Task 8.11: one named test per issue raised in review, shared with plugin-built.spec.ts.
test.describe("review issues (task 8.11)", () => {
  reviewIssueTests(async (page, tab) => { await plugin(page, tab); });
});
