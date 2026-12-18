// Generated L3 scenarios of the desktop view (docs/testing/scenario-model.md): one test per row of the pairwise
// covering array over the desktop world model (model/world.ts), each checked against the outcome the specs predict
// (model oracle) and against invariants that hold for every world (no clipped or overflowing text, no
// "undefined"/"NaN", no em dash, axe clean, no page errors) on Accounts, Asks, the Ask picker and Settings.
import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { emit, open } from "./fake";
import { covered, pairs } from "./model/pairwise";
import { FACTORS, FORBIDDEN, ROWS, SETUP_FACTORS, SETUP_FORBIDDEN, SETUP_ROWS, concretize, concretizeSetup, noTeamWorld, type SetupWorld, type World } from "./model/world";

const BAD_TEXT = /\bundefined\b|\bNaN\b|\bnull\b|\[object|Infinity|\u2014/;

async function invariants(page: Page, where: string) {
  await page.waitForFunction(() => document.getAnimations().filter((a) => a.effect?.getTiming().iterations !== Infinity).length === 0);
  const text = await page.locator(".window").innerText();
  expect.soft(text.match(BAD_TEXT)?.[0], `${where}: bad text`).toBeUndefined();
  const problems = await page.evaluate(() => {
    const win = document.querySelector(".window")!.getBoundingClientRect();
    const out: string[] = [];
    const doc = document.scrollingElement!;
    if (doc.scrollWidth > doc.clientWidth + 1) out.push(`page scrolls sideways (${doc.scrollWidth} > ${doc.clientWidth})`);
    for (const el of document.querySelectorAll<HTMLElement>(".window *")) {
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height || el.closest("[hidden]") || getComputedStyle(el).visibility === "hidden") continue;
      const name = `${el.tagName.toLowerCase()}.${[...el.classList].join(".")} "${(el.textContent || "").trim().slice(0, 40)}"`;
      // Nothing sticks out of the popover sideways (scroll containers clip on purpose).
      if (!el.closest(".provider-pick, .tabs") && (r.left < win.left - 1 || r.right > win.right + 1)) out.push(`outside the window: ${name}`);
      // Controls and badges never clip their label (an ellipsis is a choice, not a clip).
      if (el.matches("button, .badge, .btn") && getComputedStyle(el).textOverflow !== "ellipsis" && el.scrollWidth > el.clientWidth + 1) out.push(`clipped: ${name}`);
      // Text never spills out of its own box into a neighbour (an unbreakable email next to "14% left").
      const cs = getComputedStyle(el);
      if (el.matches(".grow, .title, .sub, .hint, .say, .note, p") && cs.overflowX === "visible" && el.scrollWidth > el.clientWidth + 1) out.push(`spills: ${name}`);
      // One-line controls stay one line.
      if (el.matches(".btn, .badge, .seg button, .tab") && !el.matches(".row-btn")) {
        const range = document.createRange(); range.selectNodeContents(el);
        const lh = parseFloat(getComputedStyle(el).lineHeight) || parseFloat(getComputedStyle(el).fontSize) * 1.3;
        if ([...range.getClientRects()].reduce((s, x) => Math.max(s, x.bottom), 0) - [...range.getClientRects()].reduce((s, x) => Math.min(s, x.top), Infinity) > lh * 1.6)
          out.push(`wraps: ${name}`);
      }
    }
    return [...new Set(out)];
  });
  expect.soft(problems, `${where}: layout`).toEqual([]);
  const axe = await new AxeBuilder({ page }).include(".window").withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect.soft(axe.violations.map((v) => `${v.id} ${v.nodes.map((n) => n.target).join(",")}`), `${where}: axe`).toEqual([]);
}

test("model: the covering array covers every feasible pair and breaks no constraint", () => {
  const all = pairs(FACTORS, FORBIDDEN);
  const got = covered(ROWS as unknown as Record<string, string>[]);
  expect([...all].filter((p) => !got.has(p))).toEqual([]);
  const forbidden = new Set(FORBIDDEN.map(([a, x, b, y]) => (a < b ? `${a}=${x}|${b}=${y}` : `${b}=${y}|${a}=${x}`)));
  expect([...got].filter((p) => forbidden.has(p))).toEqual([]);
  // Exhaustive would be every combination; the array is a small fraction of it.
  const exhaustive = Object.values(FACTORS).reduce((n, l) => n * l.length, 1);
  expect(ROWS.length).toBeLessThan(60);
  expect(ROWS.length * 1000).toBeLessThan(exhaustive);
});

ROWS.forEach((w: World, i) => {
  const name = Object.entries(w).map(([k, v]) => `${k}=${v}`).join(" ");
  test(`model row ${i + 1}: ${name}`, async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    const { fx, expect: want, look } = concretize(w);
    await open(page, fx);
    await emit(page, "kc://placed", look);
    await emit(page, "kc://go", "accounts");
    const tab = (n: RegExp) => page.getByRole("tab", { name: n });
    await expect(tab(/Accounts/)).toHaveAttribute("aria-selected", "true");

    // Accounts
    await expect(page.getByText("No accounts yet.", { exact: true })).toHaveCount(want.noAccounts ? 1 : 0);
    await expect(page.getByRole("button", { name: "Connect account" })).toHaveCount(want.startButtons ? 1 : 0);
    await expect(page.getByRole("heading", { name: "Your queue" })).toHaveCount(want.chain ? 1 : 0);
    if (want.spareText) await expect(page.locator(".chain .last .sub")).toHaveText(want.spareText);
    const low = page.locator(".notice.low");
    if (want.low) await expect(low).toContainText(want.low); else await expect(low).toHaveCount(0);
    if (want.ownBadge) await expect(page.locator(".card").first().getByText(want.ownBadge, { exact: true })).toBeVisible();
    const firstCard = page.locator(".card").first();
    await expect(firstCard.getByRole("button", { name: "Sign in again" })).toHaveCount(want.relogin ? 1 : 0);
    if (want.relogin) await expect(firstCard.locator(".u-pad-bar.stale")).toHaveCount(1); // usage kept, dimmed
    await expect(page.locator(".bar .danger")).toHaveCount(want.receivedDanger ? 1 : 0);
    await invariants(page, "accounts");

    // Asks
    const count = tab(/Asks/).locator(".count");
    if (want.asksCount) await expect(count).toHaveText(want.asksCount); else await expect(count).toHaveCount(0);
    await tab(/Asks/).click();
    await expect(page.getByRole("heading", { name: new RegExp(`^Ask someone in `) })).toBeVisible();
    await expect(page.getByText("You have 5 open asks. Wait for an answer first.", { exact: true })).toHaveCount(want.fiveAsks ? 1 : 0);
    const askButtons = page.locator('[data-action="request"]');
    for (const b of await askButtons.all()) await (want.fiveAsks ? expect(b).toBeDisabled() : expect(b).toBeEnabled());
    if (want.seeAll) await expect(page.getByRole("button", { name: want.seeAll })).toBeVisible();
    await expect(page.getByText(/is sharing yet\.$/)).toHaveCount(want.nobody ? 1 : 0);
    await expect(page.getByText("Nothing left to give", { exact: true })).toHaveCount(want.noRoom ? 1 : 0);
    if (want.usdGive) await expect(page.getByRole("button", { name: /^Yes, give \$/ })).toBeVisible();
    await invariants(page, "asks");

    // Ask picker: with 5 open asks only "See all N" (more than the top 3) still opens it, to look.
    const openers = page.locator('[data-action="ask-pick"]:not([disabled])');
    await expect(openers).toHaveCount(want.nobody || (want.fiveAsks && !want.seeAll) ? 0 : want.fiveAsks ? 1 : want.seeAll ? 2 : 1);
    if (await openers.count()) {
      await openers.first().click();
      await expect(page.getByRole("dialog")).toBeVisible();
      if (want.askOnlySection) await expect(page.getByRole("heading", { name: want.askOnlySection })).toBeVisible();
      else await expect(page.getByRole("heading", { name: / · ask only$/ })).toHaveCount(0);
      await invariants(page, "ask picker");
      await page.keyboard.press("Escape");
      await expect(page.getByRole("dialog")).toHaveCount(0);
    }

    // Settings
    await page.getByRole("button", { name: "Settings" }).click();
    await expect(page.getByRole("group", { name: "Theme" })).toBeVisible();
    await invariants(page, "settings");
    expect.soft(errors).toEqual([]);
  });
});

for (const state of ["many", "none"] as const) {
  test(`model: no home team (${state}) shows only the notice and reads no group route`, async ({ page }) => {
    const { fx, text } = noTeamWorld(state);
    await open(page, fx);
    await expect(page.getByText(text, { exact: true })).toBeVisible();
    await page.getByRole("tab", { name: /Asks/ }).click();
    await expect(page.getByText(text, { exact: true })).toBeVisible();
    expect(fx.reads!.filter((p) => !["/api/app/me", "/api/app/providers"].includes(p))).toEqual([]);
    await invariants(page, `no team ${state}`);
  });
}

test("setup model: the covering array covers every feasible pair", () => {
  const got = covered(SETUP_ROWS as unknown as Record<string, string>[]);
  expect([...pairs(SETUP_FACTORS, SETUP_FORBIDDEN)].filter((p) => !got.has(p))).toEqual([]);
});

SETUP_ROWS.forEach((w: SetupWorld, i) => {
  test(`setup row ${i + 1}: ${Object.entries(w).map(([k, v]) => `${k}=${v}`).join(" ")}`, async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    const c = concretizeSetup(w);
    await page.addInitScript((local) => { (globalThis as any).kcReplies = { local_server: async () => local, sign_in: () => new Promise(() => {}) }; }, c.local);
    await open(page, c.fx, c.status);
    await emit(page, "kc://placed", c.look);
    const want = c.expect;
    if (want.linkText) await expect(page.getByRole("heading", { name: want.linkText })).toBeVisible();
    if (want.a1) await expect(page.getByText("KeyConnect on this computer", { exact: true })).toBeVisible();
    else await page.waitForTimeout(150);
    await expect(page.getByText("KeyConnect on this computer", { exact: true })).toHaveCount(want.a1 ? 1 : 0);
    await expect(page.getByRole("heading", { name: "Sign in to KeyConnect" })).toHaveCount(want.again ? 1 : 0);
    if (want.again && want.rows) await expect(page.locator(".acct")).toHaveCount(want.rows);
    if (want.again && !want.rows) await expect(page.getByText(c.host)).toBeVisible();
    if (want.wizardSignIn) await expect(page.locator('.steps [aria-current="step"]')).toContainText("Sign in");
    await invariants(page, "setup");
    if (want.other) {
      await page.getByRole("button", { name: "Other server" }).click();
      await expect(page.getByLabel("Server", { exact: true })).toHaveValue(c.server);
      await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
      await invariants(page, "other server");
    }
    if (want.add) {
      await page.getByRole("button", { name: "Settings" }).click();
      await expect(page.locator(".acct")).toHaveCount(c.rows);
      await expect(page.locator('.acct[aria-current="true"]')).toContainText(c.host);
      await invariants(page, "settings");
      await page.getByRole("button", { name: "Add account" }).click();
      await expect(page.getByRole("heading", { name: "Add account" })).toBeVisible();
      await invariants(page, "add account");
      await page.getByRole("button", { name: "Sign in", exact: true }).click();
      await expect(page.getByRole("dialog", { name: "Finish in your browser" })).toBeVisible();
      await invariants(page, "finish in your browser");
    }
    expect.soft(errors).toEqual([]);
  });
});
