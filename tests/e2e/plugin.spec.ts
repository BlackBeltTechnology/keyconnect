// Stack L3 of the KeyConnect plugin inside the real LiteLLM admin site (admin-plugin; tasks 6.3, 6.13, 6.15, 8.10,
// 8.12). Config: plugin-stack.config.ts (serial, its own slot run; it resets the install to "no group" first, so it
// must not share a stack run with other suites). Run on slot N:
//   eval "$(ops/test-stack.sh env N)"; KC_STACK_UP=1 npx --prefix tests/e2e playwright test -c tests/e2e/plugin-stack.config.ts
import { execFileSync } from "node:child_process";
import { createHmac } from "node:crypto";
import { fileURLToPath } from "node:url";
import { expect, test, type Frame, type Page } from "@playwright/test";
import { dialogs, invariants } from "./admin-invariants";
import { resetRateLimits } from "./fixtures";
import { membership } from "./membership";

const BASE = process.env.KC_BASE_URL ?? `http://localhost:${process.env.KEYCONNECT_HTTP_PORT ?? 8480}`;
const GW = (() => { const u = new URL(BASE); return `${u.protocol}//gateway.${u.host}`; })(); // Chromium resolves *.localhost
const ROOT = fileURLToPath(new URL("../../", import.meta.url));
const SLOT = (process.env.COMPOSE_PROJECT_NAME ?? "keyconnect-s0").split("-s").pop() ?? "0";
type User = { username: string; password: string };

function psql(sql: string): string {
  return execFileSync(`${ROOT}/ops/test-stack.sh`, [SLOT, "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "keyconnect", "-At", "-c", sql], { cwd: ROOT, encoding: "utf8" });
}
/** A fresh install as far as the plugin can tell: no live group (each deleted through the membership service). */
function noGroups(): void {
  for (const id of psql("select id from groups where deleted_at is null").split("\n").filter(Boolean)) membership("group-delete", id);
}
/** Clears every admin, grants one new, seated admin (tests/integration/websec_seats.py). */
function oneAdmin(): User {
  const out = execFileSync("uv", ["run", "python", "tests/integration/websec_seats.py", "1"], { cwd: ROOT, encoding: "utf8" });
  return JSON.parse(out.trim().split("\n").pop()!);
}
function totp(secret: string): string {
  const msg = Buffer.alloc(8);
  msg.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)));
  const mac = createHmac("sha1", secret).update(msg).digest();
  const o = mac[mac.length - 1] & 0x0f;
  return String((mac.readUInt32BE(o) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}
/** The admin opens the LiteLLM admin host's root and signs in at the gate (password, then the second check). */
async function openAdminSite(page: Page, user: User): Promise<Frame> {
  await resetRateLimits();
  await page.goto(`${GW}/`);
  await page.locator("#username").fill(user.username);
  await page.locator("#password").fill(user.password);
  await page.locator("#kc-login").click();
  const secret = await page.locator("input[name=totpSecret]").inputValue();
  await page.locator("#totp").fill(totp(secret));
  await page.locator("#userLabel").fill("phone");
  await page.locator("#saveTOTPBtn").click();
  return pluginFrame(page);
}
async function pluginFrame(page: Page): Promise<Frame> {
  // LiteLLM's UI loads, goes through its own SSO and comes back: the frame is re-created on the way
  await expect(page.frameLocator('iframe[src*="/kc-plugin"]').locator(".pl-ident")).toContainText("Signed in through LiteLLM as", { timeout: 90_000 });
  return page.frames().find((x) => x.url().includes("/kc-plugin/"))!;
}

/** The fake Claude of the accounts overlay (tests/integration/shared_login.py); "skip" without the overlay. */
const claude = (...args: string[]) => execFileSync("uv", ["run", "python", "tests/integration/shared_login.py", ...args], { cwd: ROOT, encoding: "utf8" }).trim().split("\n").pop()!;

test.describe.configure({ mode: "serial" });

test("a server set up from a file: groups exist, nobody is in one; the first admin chooses theirs and is on People", async ({ page }) => {
  test.setTimeout(300_000);
  noGroups();
  for (const g of ["design", "platform"]) membership("group-ensure", g);
  const f = await openAdminSite(page, oneAdmin());
  await expect(f.locator("h1")).toHaveText("Welcome to KeyConnect");
  await invariants(page, "iframe");
  if (process.env.KC_SHOTS) await page.screenshot({ path: `${process.env.KC_SHOTS}/first-pick.png` });
  await f.getByLabel("Your group").selectOption("platform");
  await f.getByRole("button", { name: "Join group" }).click();
  await expect(f.locator("h1")).toHaveText("People");
  await expect(f.locator('[data-action="addOpen"]')).toBeFocused();
  const me = f.locator("tbody tr", { hasText: "Realm admin" });
  await expect(me).toContainText("platform");
  await me.locator("[data-row-main]").click(); // an admin's sign-in is reset on the server: nothing offered here
  await expect(dialogs(f)).toContainText("Home group");
  await expect(dialogs(f)).not.toContainText("Set a temporary password");
  await expect(dialogs(f)).not.toContainText("Remove passkeys");
});

test("setup in a few clicks: first admin, Welcome to KeyConnect, a group and a person in at most 4 clicks; the person signs in with the temporary password", async ({ page, browser }) => {
  test.setTimeout(300_000);
  noGroups();
  const admin = oneAdmin();
  const visited: string[] = [];
  page.on("framenavigated", (f) => visited.push(f.url()));
  const f = await openAdminSite(page, admin); // D14: a first visit to "/" opens the KeyConnect workspace
  await expect(f.locator("h1")).toHaveText("Welcome to KeyConnect");
  let clicks = 0;
  const click = async (loc: ReturnType<Frame["locator"]>) => { clicks++; await loc.click(); };
  await f.locator("#fr-name").fill("team");
  await click(f.getByRole("button", { name: "Create group" }));
  await expect(f.locator("h1")).toHaveText("People");
  await expect(f.locator('[data-action="addOpen"]')).toBeFocused();
  await expect(f.locator(".toast, [data-slot=toast]")).toHaveCount(0);
  await click(f.locator('[data-action="addOpen"]'));
  const email = `nina.berg.${Date.now()}@northwind.dev`;
  await f.locator("#ad-name").fill("Nina Berg");
  await f.locator("#ad-email").fill(email);
  await click(f.getByRole("button", { name: "Add person" }));
  await expect(dialogs(f)).toContainText("Nina Berg was added to team");
  await expect(dialogs(f).getByRole("button", { name: "Copy" })).toBeVisible();
  const temp = (await f.locator(".secret").innerText()).trim();
  expect(temp.length).toBeGreaterThanOrEqual(14);
  expect(clicks).toBeLessThanOrEqual(4);
  // no Keycloak console and no LiteLLM page (LiteLLM's own SSO round trip through /ui/login is the sign-in, not a page)
  expect(visited.filter((u) => /\/auth\/admin|[?&]page=/.test(u))).toEqual([]);
  // the admin's home group is "team" (first run), Nina's too
  expect(psql(`select g.name from memberships m join groups g on g.id = m.group_id join users u on u.id = m.user_id where u.email = '${email}' and m.kind = 'home'`).trim()).toBe("team");
  // Nina signs in to the web client with the temporary password and must choose her own
  const ctx = await browser.newContext();
  const nina = await ctx.newPage();
  await resetRateLimits();
  await nina.goto(`${BASE}/metrics`);
  await nina.locator("#username").fill(email);
  await nina.locator("#password").fill(temp);
  await nina.locator("#kc-login").click();
  await expect(nina.locator("#password-new")).toBeVisible();
  await nina.locator("#password-new").fill("Nina-own-password-2026!");
  await nina.locator("#password-confirm").fill("Nina-own-password-2026!");
  await nina.locator("#password-confirm").press("Enter");
  await nina.locator("#cancelWebAuthnAIA").click(); // "Add a passkey": Not now
  await nina.waitForURL((u) => u.pathname === "/metrics");
  await expect(nina.locator("main h1")).toBeVisible();
  await ctx.close();
});

test("every plugin page inside LiteLLM, Usage link, banner scroll, and AI Gateway remembered at '/'", async ({ page }) => {
  test.setTimeout(300_000);
  const admin = oneAdmin();
  const f = await openAdminSite(page, admin);
  for (const [tab, h1] of [["groups", "Groups"], ["models", "Models"], ["pool", "Accounts"], ["people", "People"], ["health", "Health"], ["audit", "Audit log"]]) {
    await f.locator(`[data-sidebar=sidebar] [data-action="tab"][data-value="${tab}"]`).click();
    await expect(f.locator("h1")).toHaveText(h1);
    await invariants(page, "iframe");
  }
  await expect(f.locator("a[data-usage]")).toHaveAttribute("href", `${BASE}/metrics?scope=all`);
  // LiteLLM's "Environment-credential login is enabled" banner sits above the frame: the page still reaches its end
  await f.locator('[data-sidebar=sidebar] [data-value="groups"]').click();
  const last = f.locator(".settings section").last();
  await last.scrollIntoViewIfNeeded();
  const box = await page.locator("iframe").boundingBox();
  const lastBox = await last.boundingBox();
  expect(lastBox!.y + Math.min(lastBox!.height, 40)).toBeLessThanOrEqual(page.viewportSize()!.height);
  expect(lastBox!.y).toBeGreaterThanOrEqual(box!.y);
  // the realm admin's audit lists the plugin's own writes
  await f.locator('[data-sidebar=sidebar] [data-value="audit"]').click();
  await expect(f.locator("table")).toContainText("Person added");
  // D14: after choosing AI Gateway in LiteLLM's switcher, "/" stays in AI Gateway
  await page.evaluate(() => localStorage.setItem("litellm_plugin_mode", "ai-gateway"));
  await page.goto(`${GW}/`);
  await page.waitForURL((u) => u.pathname.startsWith("/ui"));
  await page.waitForTimeout(3_000);
  expect(page.frames().some((x) => x.url().includes("/kc-plugin/"))).toBe(false);
  expect(await page.evaluate(() => localStorage.getItem("litellm_plugin_mode"))).toBe("ai-gateway");
});

test("people drawer: suspend and restore the new person, a temporary password for them, Health and Models", async ({ page }) => {
  test.setTimeout(300_000);
  const admin = oneAdmin();
  const f = await openAdminSite(page, admin);
  await f.locator('[data-sidebar=sidebar] [data-value="people"]').click();
  await f.locator("tr", { hasText: "Nina Berg" }).first().locator("td").nth(1).click();
  await expect(f.locator(".drawer")).toBeVisible();
  await f.getByRole("button", { name: "Suspend" }).click();
  await dialogs(f).last().getByRole("button", { name: "Suspend" }).click();
  await expect(f.getByRole("button", { name: "Restore access" })).toBeVisible();
  await f.getByRole("button", { name: "Restore access" }).click();
  await expect(f.getByRole("button", { name: "Suspend" })).toBeVisible();
  await f.getByRole("button", { name: "Set a temporary password" }).click();
  await expect(f.locator(".drawer .secret")).toBeVisible();
  await page.keyboard.press("Escape");
  await f.locator('[data-sidebar=sidebar] [data-value="health"]').click();
  await expect(f.locator(".check-name").first()).toBeVisible({ timeout: 60_000 });
  await expect(f.locator("main")).toContainText("Postgres");
  await expect(f.locator("main")).not.toContainText("postgresql://");
});

test("a shared sign-in inside LiteLLM: added, capped, ended by the provider, signed in again; nothing blocked by the security policy", async ({ page }) => {
  test.skip(claude("point") === "skip", "needs KC_OVERLAY=tests/integration/accounts_compose.yaml");
  test.setTimeout(300_000);
  const blocked: string[] = [];
  page.on("console", (m) => { if (/Content Security Policy/i.test(m.text()) && m.location().url.includes("/kc-plugin")) blocked.push(m.text()); });
  const f = await openAdminSite(page, oneAdmin()), dialog = dialogs(f), name = `Company Claude ${Date.now() % 10000}`;
  await f.locator('[data-sidebar=sidebar] [data-value="pool"]').click();
  await f.getByRole("button", { name: "Add shared provider" }).click();
  await expect(f.locator("#sp-q")).toHaveAttribute("placeholder", /^Search 1\d\d providers$/); // the server's whole catalogue
  await invariants(page, "iframe");
  const signIn = async () => {
    // the app's link opens from the top window and leaves LiteLLM's page as it is; this computer has no app: paste
    const asked: string[] = [], cdp = await page.context().newCDPSession(page);
    await cdp.send("Page.enable");
    cdp.on("Page.frameRequestedNavigation", (e) => asked.push(e.url));
    await dialog.getByRole("link", { name: "Continue with Claude" }).click();
    await expect.poll(() => asked[0]).toMatch(/^keyconnect:\/\/signin\?server=http/);
    await expect(dialog).toContainText("Finish in your browser");
    await dialog.getByRole("button", { name: "Paste the address instead" }).click();
    const url = await dialog.getByRole("link", { name: "Open Claude" }).getAttribute("href");
    await f.locator("#signin-url").fill(claude("approve", url!));
    await dialog.getByRole("button", { name: "Connect" }).click();
    await expect(dialog).toHaveCount(0, { timeout: 30_000 });
  };
  await dialog.getByRole("button", { name: "Claude", exact: true }).click();
  await f.locator("#sp-name").fill(name);
  await dialog.getByRole("button", { name: "Sign in to Claude" }).click();
  await signIn();
  const id = psql(`select id from accounts where label = '${name}' and shared_all`).trim();
  expect(id).not.toBe("");
  try {
    await f.getByRole("button", { name: "Expand all" }).click();
    const row = f.getByRole("button", { name: new RegExp(`^${name}`) });
    await expect(row).toContainText("Shared with all groups · managed by");
    await row.click();
    await f.locator("#cap-team").fill("40");
    await dialog.getByRole("region", { name: "Unsaved changes" }).getByRole("button", { name: "Save", exact: true }).click();
    await expect(dialog.getByRole("region", { name: "Unsaved changes" })).toHaveCount(0);
    expect(psql(`select shared_caps from accounts where id = '${id}'`)).toContain("40");
    await page.keyboard.press("Escape");

    expect(claude("end", id)).toBe("needs_login");
    await f.locator('[data-sidebar=sidebar] [data-value="people"]').click();
    const notice = f.locator("[data-slot=toast]", { hasText: "is signed out" });
    await expect(notice).toContainText(`${name} is signed out`, { timeout: 90_000 }); // the open page notices by itself
    await notice.getByRole("button", { name: `Sign in again to ${name}` }).click();
    await signIn();
    await expect(notice).toHaveCount(0);
    expect(psql(`select status, shared_caps from accounts where id = '${id}'`)).toMatch(/^active\|.*40/);

    await f.locator('[data-sidebar=sidebar] [data-value="pool"]').click();
    await row.click();
    await dialog.getByRole("button", { name: "Disconnect" }).click();
    await expect(dialog).toContainText(`Disconnect ${name}?`);
    await dialog.getByRole("button", { name: "Disconnect" }).click();
    await expect(row).toHaveCount(0);
    expect(psql(`select status from accounts where id = '${id}'`).trim()).toBe("disconnected");
    await expect.poll(() => psql(`select count(*) from account_credentials where account_id = '${id}'`).trim(), { timeout: 60_000 }).toBe("0");
    await f.locator('[data-sidebar=sidebar] [data-value="audit"]').click();
    await expect(f.locator("tbody tr").first()).toContainText("Account disconnected");
    expect(blocked).toEqual([]);
  } finally {
    if (psql(`select status from accounts where id = '${id}'`).trim() !== "disconnected") claude("gone", id);
  }
});
