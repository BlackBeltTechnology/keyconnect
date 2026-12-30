// WP-sync L3 (identity / litellm-admin frontend quirks), web client on the shared mock (web-api.ts) except
// F108, which uses the real stack: a real session, a real key, an admin delete in LiteLLM and real reconciles.
import { expect, signInAs, test } from "./fixtures";
import { mockApi, PAGES } from "./web-api";
import type { Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const scopes = (page: Page) => page.locator('[data-action="metrics-scope"]');
const SECRET = "sk-kc-N3w9xTqL2vR8mZ4pB7cY1dF6"; // the shared mock's created key

async function secretAnywhere(page: Page): Promise<number> {
  return page.evaluate((s) => {
    const nodes = [...document.querySelectorAll("*")].filter((e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent?.includes(s)));
    const attrs = [...document.querySelectorAll("*")].filter((e) => [...e.attributes].some((a) => a.value.includes(s)));
    const stores = [localStorage, sessionStorage].flatMap((st) => Object.keys(st).filter((k) => (st.getItem(k) ?? "").includes(s) || k.includes(s)));
    return nodes.length + attrs.length + stores.length;
  }, SECRET);
}

test("5.58 F101 admin: no gateway./kcadmin. links on any sidebar route; /admin renders the not-found view", async ({ page }) => {
  test.slow();
  await mockApi(page, { me: { is_admin: true } });
  for (const p of [...PAGES, "/admin"]) {
    await page.goto(p);
    await expect(page.locator("main")).toBeVisible();
    const hrefs = await page.locator("[href]").evaluateAll((els) => els.map((e) => e.getAttribute("href") ?? ""));
    expect(hrefs.filter((h) => /(^|\/\/)(gateway|kcadmin)\./.test(h)), p).toEqual([]);
  }
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
});

test("5.59 F103 admin without a group: me -> All groups -> group -> me; final state equals the first visit", async ({ page }) => {
  await mockApi(page, { me: { is_admin: true, group: null, group_state: "none" } });
  await page.goto("/metrics");
  // "Updated hh:mm" follows the clock; a minute can roll over during the test (CI run 45835023514).
  const text = async () => (await page.locator("main").innerText()).replace(/Updated \d{1,2}:\d{2}/g, "Updated <time>");
  await expect(page.getByText("You have no group")).toBeVisible();
  await expect(page.getByRole("button", { name: /All models/ }).or(page.getByRole("combobox", { name: /Models/ })).first()).toBeVisible();
  const first = await text();
  await scopes(page).filter({ hasText: "All groups" }).click();
  await expect(page.getByText("You have no group")).toHaveCount(0);
  await expect(page.locator("main")).toContainText("Cached input");
  await scopes(page).filter({ hasText: "My group" }).click();
  await expect(page.getByText("You have no group")).toBeVisible();
  await scopes(page).filter({ hasText: /^Me$/ }).click();
  await expect(page.getByText("You have no group")).toBeVisible();
  await expect.poll(text).toBe(first); // the filters are drawn just after the page
});

test("5.67 F316 admin without a home group: All groups renders data, My group says You have no group", async ({ page }) => {
  await mockApi(page, { me: { is_admin: true, group: null, group_state: "none" } });
  await page.goto("/metrics");
  await scopes(page).filter({ hasText: "All groups" }).click();
  await expect(page.locator("main")).toContainText("Cached input");
  await scopes(page).filter({ hasText: "My group" }).click();
  await expect(page.getByText("You have no group")).toBeVisible();
  await expect(page.locator("main")).not.toContainText("Cached input");
});

test("5.66 F308 moved to data while on My group: the next render after a tab switch shows data only", async ({ page }) => {
  const mock = await mockApi(page);
  await page.goto("/metrics");
  await scopes(page).filter({ hasText: "My group" }).click();
  await expect(scopes(page).filter({ hasText: "My group" })).toContainText("platform");
  mock.state.me = { ...mock.state.me, group: { id: "g-data", name: "data" } }; // the admin's move, server side
  await page.getByRole("link", { name: "Performance" }).click();
  await expect(scopes(page).filter({ hasText: "My group" })).toContainText("data");
  await expect(page.locator("main")).not.toContainText("platform");
});

test("5.64 F301 the secret is shown once: Back and a hard reload leave only the prefix, in no DOM node or storage", async ({ page }) => {
  await mockApi(page);
  await page.goto("/api-access");
  await page.getByRole("button", { name: "New key" }).click();
  await page.getByLabel("Name", { exact: true }).fill("build-server");
  await page.getByRole("button", { name: "Create key" }).click();
  const dialog = page.getByRole("dialog", { name: "Key created" });
  await expect(dialog).toContainText(SECRET);
  await expect(dialog).toContainText("Copy it now, it won't be shown again.");
  await page.goto("/metrics"); // navigates away with the secret still on screen
  await page.goBack();
  await expect(page.locator("main")).toContainText("sk-kc-N3w9…");
  expect(await secretAnywhere(page)).toBe(0);
  await page.reload();
  await expect(page.locator("main")).toContainText("sk-kc-N3w9…");
  expect(await secretAnywhere(page)).toBe(0);
});

test("5.65 F302 double-click Revoke, then double-click Revoke key: one dialog, one request, row gone, one toast", async ({ page }) => {
  const mock = await mockApi(page);
  await page.goto("/api-access");
  const laptop = page.getByRole("row").filter({ hasText: /^laptop/ });
  await laptop.getByRole("button", { name: "Revoke" }).dblclick({ delay: 50 });
  const confirm = page.getByRole("dialog", { name: "Revoke key" });
  await expect(confirm).toBeVisible(); // the 2nd click on the backdrop did not close it
  await confirm.getByRole("button", { name: "Revoke key" }).dblclick({ delay: 50 });
  await expect(laptop).toHaveCount(0);
  await expect(page.getByText("laptop no longer works and is deleted.")).toHaveCount(1);
  expect(mock.state.calls.filter((c) => c.startsWith("DELETE /api/web/keys/"))).toHaveLength(1);
});

// ---- real stack
const ROOT = fileURLToPath(new URL("../..", import.meta.url));
// the slot's stack (ops/test-stack.sh N): compose over its exported module configs; "--profile replicas" keeps the
// argument shape (an inactive profile)
const SLOT = (process.env.COMPOSE_PROJECT_NAME ?? "keyconnect-s0").split("-s").pop() ?? "0";
const COMPOSE = [join(ROOT, "ops/test-stack.sh"), SLOT, "--profile", "replicas"];
const RECONCILE = "import asyncio; from keyconnect_api.identity import service; asyncio.run(service.get().reconcile())";
const LITELLM = `http://127.0.0.1:${process.env.KC_PORT_LITELLM_A ?? "14000"}`;

function masterKey(): string {
  const line = readFileSync(join(ROOT, "ops/.env"), "utf8").split("\n").find((l) => l.startsWith("LITELLM_MASTER_KEY="));
  return (line ?? "").split("=", 2)[1].replace(/^"|"$/g, "");
}

test("5.63 F108 a key deleted by an admin in LiteLLM is Revoked by reconcile: it leaves the list and is not recreated", async ({ page, request }, info) => {
  test.skip(info.project.name !== "light", "one real-stack run is enough");
  test.slow();
  await signInAs(page, undefined, "/api-access");
  const name = `f108-${Date.now()}`;
  await page.getByRole("button", { name: "New key" }).click();
  await page.getByLabel("Name", { exact: true }).fill(name);
  await page.getByRole("button", { name: "Create key" }).click();
  const dialog = page.getByRole("dialog", { name: "Key created" });
  const secret = ((await dialog.locator("code").first().innerText()) || "").trim();
  expect(secret).toMatch(/^sk-kc-/);
  await dialog.getByRole("button", { name: "Done" }).click();
  const row = page.getByRole("row").filter({ hasText: name });
  await expect(row).toContainText("Active");
  const del = await request.post(`${LITELLM}/key/delete`, { headers: { Authorization: `Bearer ${masterKey()}` }, data: { keys: [secret] } });
  expect(del.ok()).toBe(true);
  for (let i = 0; i < 2; i++) {
    execFileSync(COMPOSE[0], [...COMPOSE.slice(1), "exec", "-T", "keyconnect-api", "/venv/bin/python", "-c", RECONCILE], { cwd: ROOT, stdio: "pipe" });
    await page.reload();
    await expect(page.getByRole("row").filter({ hasText: name })).toHaveCount(0);
  }
});
