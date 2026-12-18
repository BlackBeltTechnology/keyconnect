// L3 on the slot stack (group-admins-and-admin-plugin 5.3/6.14 and 5.5, stream F), real sign-in and data, no mock API:
// - spare order: Ana sets "Try first" and a strategy in My group, the live preview names an account, she saves, and
//   Bob's next new conversation is served by that same account (the key the fake provider sees);
// - invitation: Ana invites Ben (home: another group) as ask-only, Ben sees the card and joins; Ana then sees Ben as
//   an ask-only member, and Ben's home group stays his own.
// Needs the accounts overlay (KC_OVERLAY=tests/integration/accounts_compose.yaml) for the DeepSeek-at-the-fake setup
// (stack_order_world.py). Run: npx --prefix tests/e2e playwright test group-admin-stack --project light
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { expect, test, type Browser, type Page } from "@playwright/test";
import { expectAccessible, signInAs } from "./fixtures";
import { admin } from "./keycloak-admin";
import { membership } from "./membership";

const ROOT = fileURLToPath(new URL("../..", import.meta.url));
const FAKE = `http://127.0.0.1:${process.env.KC_PORT_FAKE ?? "19000"}`;
const PASSWORD = "Group-admin-stack-1";

test.describe.configure({ mode: "serial" });
test.beforeEach(({}, info) => test.skip(info.project.name !== "light", "stack state: runs once (light project)"));

type World = { group: string; ana: { username: string; password: string }; bob: { uid: string; key: string };
  owners: Record<string, { uid: string; secret: string; label: string }>; litellm: string };

const world = (): World => JSON.parse(execFileSync("uv", ["run", "python", "tests/e2e/stack_order_world.py"], { cwd: ROOT, encoding: "utf8" }).trim().split("\n").pop()!);

async function servedBy(w: World, content: string): Promise<string | undefined> {
  await fetch(`${FAKE}/_reset`, { method: "POST" });
  const r = await fetch(`${w.litellm}/v1/chat/completions`, {
    method: "POST", headers: { Authorization: `Bearer ${w.bob.key}`, "content-type": "application/json" },
    body: JSON.stringify({ model: "deepseek/deepseek-chat", max_tokens: 32, messages: [{ role: "user", content }] }),
  });
  expect(r.status, await r.clone().text()).toBe(200);
  const log: { headers?: Record<string, string> }[] = await (await fetch(`${FAKE}/_requests`)).json();
  const auth = log.map((x) => x.headers?.authorization ?? "").join(" ");
  return Object.entries(w.owners).find(([, o]) => auth.includes(o.secret))?.[0];
}

async function previewSays(page: Page, w: World, first: string) {
  await page.getByLabel("Person", { exact: true }).selectOption(w.bob.uid);
  await expect(page.locator(".oe-preview .answer-t")).toContainText(`${w.owners[first].label}, owned by ${first}`);
}

test("spare order: Try first and a strategy; the preview and the next routing decision agree (5.3, 6.14)", async ({ page }) => {
  test.setTimeout(240_000);
  const w = world();
  await signInAs(page, w.ana, "/group/order");
  await expect(page.locator("main h1")).toHaveText("Spare order");
  // a strategy, then Carol tried first: the preview answers with Carol's account before anything is saved
  await page.locator("#go-s-room").evaluate((e: HTMLElement) => e.click());
  await page.getByLabel("Person to try first").selectOption(w.owners.Carol.uid);
  await expect(page.getByText("Not saved yet. The preview already uses it.")).toBeVisible();
  await previewSays(page, w, "Carol");
  await page.locator('[data-action="ga-order-save"]').click();
  await expect(page.getByText("Saved. Used for the next new conversation.")).toBeVisible();
  expect(await servedBy(w, `conversation ${Date.now()} a`)).toBe("Carol");
  await expectAccessible(page);
  // Ben instead: remove Carol, add Ben, save; the next new conversation follows
  await page.locator('[data-action="goUnpin"]').first().click();
  await page.getByLabel("Person to try first").selectOption(w.owners.Ben.uid);
  await previewSays(page, w, "Ben");
  await page.locator('[data-action="ga-order-save"]').click();
  await expect(page.getByText("Saved. Used for the next new conversation.")).toBeVisible();
  expect(await servedBy(w, `conversation ${Date.now()} b`)).toBe("Ben");
});

async function person(first: string, home: string): Promise<{ id: string; username: string; password: string; email: string }> {
  const api = await admin();
  const username = `ga-${first.toLowerCase()}-${Date.now().toString(36)}`;
  const email = `${username}@example.com`;
  const res = await api("POST", "/keyconnect/users", { username, email, firstName: first, lastName: "Northwind", enabled: true, emailVerified: true,
    credentials: [{ type: "password", value: PASSWORD, temporary: false }] });
  expect(res.status).toBe(201);
  const id = res.headers.get("location")!.split("/").pop()!;
  membership("user", id, "--name", `${first} Northwind`, "--email", email);
  membership("home", id, membership("group-ensure", home).group as string);
  return { id, username, password: PASSWORD, email };
}

async function as(browser: Browser, who: { username: string; password: string }, path: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await signInAs(page, who, path);
  return page;
}

test("invitation: invite, the card on every page, Join; then ask-only for Ana, home kept for Ben (5.5)", async ({ browser }) => {
  test.setTimeout(180_000);
  const tag = Date.now().toString(36);
  const design = `design-${tag}`, platform = `platform-${tag}`;
  const ana = await person("Ana", design);
  membership("grant", ana.id, "keyconnect-group-admin");
  const ben = await person("Ben", platform);

  const a = await as(browser, ana, "/group/members");
  await a.locator('[data-action="ga-add"]').click();
  await a.locator("#add-email").fill(ben.email);
  await a.locator('[data-action="ga-lookup"]').click();
  await expect(a.getByRole("dialog")).toContainText("Joins");
  await a.locator('[data-action="ga-send-invite"]').click();
  await expect(a.locator("tbody tr", { hasText: "Ben Northwind" })).toContainText("Invited");

  const b = await as(browser, ben, "/metrics");
  const card = b.getByRole("region", { name: "Invitation" });
  await expect(card).toContainText(`Ana Northwind invites you to join ${design} as an ask-only member.`);
  await b.goto("/api-access"); // the card is on every page
  await expect(b.getByRole("region", { name: "Invitation" })).toBeVisible();
  await b.getByRole("region", { name: "Invitation" }).getByRole("button", { name: "Join" }).click();
  await expect(b.getByText(`You joined ${design} as an ask-only member`)).toBeVisible();
  const me = await (await b.request.get("/api/web/me")).json();
  expect(me.group.name).toBe(platform); // home group kept

  await a.reload();
  const row = a.locator("tbody tr", { hasText: "Ben Northwind" }).first();
  await expect(row).toContainText(`Can ask for tokens · member of ${platform}`);
  await expect(row.locator('[data-action="ga-remove"]')).toBeVisible();
  await expectAccessible(a);
});
