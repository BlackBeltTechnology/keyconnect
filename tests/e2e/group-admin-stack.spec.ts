// L3 on the slot stack (group-admins-and-admin-plugin 5.3/6.14 and 5.5, stream F), real sign-in and data, no mock API:
// - spare order: Ana sets "Try first" and a strategy in My group, the live preview names an account, she saves, and
//   Bob's next new conversation is served by that same account (the key the fake provider sees);
// - invite: Ana presses Invite person; Ben (home: another group) opens the link and joins as ask-only, his home group
//   stays his own.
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
  const row = page.locator(".oe-preview li").first();
  await expect(row).toContainText(w.owners[first].label);
  await expect(row).toContainText(first);
  await expect(row).toContainText("Answers");
}

test("spare order: Try first and a strategy; the preview and the next routing decision agree (5.3, 6.14)", async ({ page }) => {
  test.setTimeout(240_000);
  const w = world();
  await signInAs(page, w.ana, "/group/sharing");
  await expect(page.locator("main h1")).toHaveText("Sharing rules");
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

test("invite: one press, the link joins Ben once; ask-only for Ana, home kept for Ben (5.5)", async ({ browser }) => {
  test.setTimeout(180_000);
  const tag = Date.now().toString(36);
  const design = `design-${tag}`, platform = `platform-${tag}`;
  const ana = await person("Ana", design);
  membership("grant", ana.id, "keyconnect-group-admin");
  const ben = await person("Ben", platform);

  const a = await as(browser, ana, "/group/members");
  await a.locator('[data-action="ga-invite"]').click();
  const link = await a.getByRole("dialog").locator("code").innerText();

  const b = await as(browser, ben, "/metrics");
  await b.goto(new URL(link).pathname);
  await expect(b.locator("h1")).toHaveText(`Ana Northwind invited you to the ${design} group`);
  await b.getByRole("button", { name: `Join ${design}` }).click();
  await b.waitForURL("**/metrics");
  const me = await (await b.request.get("/api/web/me")).json();
  expect(me.group.name).toBe(platform); // home group kept

  await a.reload();
  const row = a.locator("tbody tr", { hasText: "Ben Northwind" }).first();
  await expect(row).toContainText(`Can ask for tokens · member of ${platform}`);
  await expect(row.locator('[data-action="ga-remove"]')).toBeVisible();
  await expect(a.locator("tbody tr", { hasText: "One person" })).toContainText("Ben Northwind");
  await expectAccessible(a);
});
