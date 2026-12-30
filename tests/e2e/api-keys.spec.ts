// API access page on the real stack (BFF session, keyconnect-api, LiteLLM): one key per submit even when the
// form is activated twice, a name in use is refused inline, revoke asks first and deletes the key (gone from the
// list, also after a reload), and copy buttons flip in place without re-rendering the page.
import { expect, signInAs, test } from "./fixtures";
import type { Page } from "@playwright/test";
import { env } from "./keycloak-admin";

const keyPosts = (page: Page) => {
  const seen: string[] = [];
  page.on("request", (r) => { if (r.method() === "POST" && new URL(r.url()).pathname === "/api/web/keys") seen.push(r.url()); });
  return seen;
};

const modelsStatus = async (page: Page, secret: string) =>
  (await page.request.get("/v1/models", { headers: { Authorization: `Bearer ${secret}` } })).status();

/** LiteLLM still has the key (`/key/info` with the master key on the test port; a deleted key is 404 or a deleted record). */
async function inLiteLLM(secret: string): Promise<boolean> {
  const r = await fetch(`http://127.0.0.1:${process.env.KC_PORT_LITELLM_A ?? 14000}/key/info?key=${encodeURIComponent(secret)}`, {
    headers: { Authorization: `Bearer ${process.env.LITELLM_MASTER_KEY ?? env("LITELLM_MASTER_KEY")}` },
  });
  if (r.status !== 200) return false;
  const info = ((await r.json()) as { info?: { deleted_at?: string; status?: string } }).info ?? {};
  return !info.deleted_at && info.status !== "deleted";
}

test.describe("API keys (real stack)", () => {
  test.skip(({ browserName }) => browserName !== "chromium", "one engine is enough for the server round trips");

  test("Enter plus a click on Create key creates one key; the same name again is refused inline; revoke removes it", async ({ page }, info) => {
    test.skip(info.project.name !== "light", "writes real keys: once, not per theme");
    await signInAs(page);
    const name = `e2e-${Date.now().toString(36)}`;
    const posts = keyPosts(page);
    await page.goto("/api-access");
    await page.getByRole("button", { name: "New key" }).click();
    await page.getByLabel("Name", { exact: true }).fill(name);
    // the staging bug: Enter, then a click (or a double click) while the first request is still in flight
    await page.evaluate(() => {
      const form = document.getElementById("new-key-form") as HTMLFormElement;
      form.requestSubmit(); // Enter
      (document.querySelector('button[form="new-key-form"]') as HTMLButtonElement).click();
      (document.querySelector('button[form="new-key-form"]') as HTMLButtonElement).click();
    });
    const created = page.getByRole("dialog", { name: "Key created" });
    // real round trip (sync lock + LiteLLM key generate): slower than 5 s on a busy CI runner
    await expect(created).toBeVisible({ timeout: 20_000 });
    const secret = (await created.locator(".copyable code").textContent())!.trim();
    expect(secret).toMatch(/^sk-kc-/);
    await expect.poll(() => modelsStatus(page, secret)).toBe(200);
    expect(await inLiteLLM(secret)).toBe(true); // the probe sees live keys
    await page.getByRole("button", { name: "Done" }).click();
    const rows = page.getByRole("row").filter({ hasText: name });
    await expect(rows).toHaveCount(1);
    expect(posts).toHaveLength(1);

    await page.getByRole("button", { name: "New key" }).click();
    await page.getByLabel("Name", { exact: true }).fill(name.toUpperCase());
    await page.getByRole("button", { name: "Create key" }).click();
    await expect(page.getByRole("dialog", { name: "New key" })).toContainText("You already have a key with this name.");
    await expect(page.getByRole("button", { name: "Create key" })).toBeEnabled();
    await page.getByRole("button", { name: "Cancel" }).click();
    await expect(rows).toHaveCount(1);

    await rows.getByRole("button", { name: "Revoke" }).click();
    const confirm = page.getByRole("dialog", { name: "Revoke key" });
    await expect(confirm).toContainText(`Revoke key ${name}? Tools using it stop working immediately.`);
    await confirm.getByRole("button", { name: "Cancel" }).click();
    await expect(rows).toHaveCount(1);
    await rows.getByRole("button", { name: "Revoke" }).click();
    await confirm.getByRole("button", { name: "Revoke key" }).click();
    await expect(page.getByText(`${name} no longer works and is deleted.`)).toBeVisible();
    await expect(rows).toHaveCount(0);
    await page.reload();
    await expect(page.locator("main h1")).toHaveText("API access");
    await expect(page.getByRole("row").filter({ hasText: name })).toHaveCount(0);
    await expect(page.locator("main")).not.toContainText("Revoked");
    expect(await modelsStatus(page, secret)).toBe(401); // refused at once
    await expect.poll(() => inLiteLLM(secret), { timeout: 60_000 }).toBe(false); // deleted, not just blocked
  });

  test("copy flips only its own button to Copied: same DOM, no layout shift, focus kept", async ({ page, context }, info) => {
    test.skip(info.project.name !== "light", "behaviour, not theme");
    await signInAs(page);
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.goto("/api-access");
    await expect(page.locator("main h1")).toHaveText("API access");
    await page.evaluate(() => { (window as unknown as { kcMain: Element | null }).kcMain = document.querySelector("main"); });
    for (const name of ["Copy base URL", "Copy"]) {
      const btn = page.getByRole("button", { name, exact: true }).first(); // pi shows several Copy buttons
      await btn.scrollIntoViewIfNeeded();
      await btn.focus();
      const before = await btn.boundingBox();
      const head = await page.locator("main h1").boundingBox();
      await btn.click();
      const copied = page.getByRole("button", { name: "Copied", exact: true });
      await expect(copied).toHaveCount(1); // only this one
      expect(await copied.boundingBox()).toEqual(before); // no layout shift
      expect(await page.locator("main h1").boundingBox()).toEqual(head);
      expect(await copied.evaluate((el) => el === document.activeElement)).toBe(true);
      expect(await page.evaluate(() => (window as unknown as { kcMain: Element | null }).kcMain === document.querySelector("main"))).toBe(true);
      await expect(page.locator(".toast")).toHaveCount(0);
      await expect(copied).toHaveCount(0, { timeout: 3000 }); // back after 1.5 s
      await expect(btn).toBeVisible();
    }
    expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("pi install"); // the first tool snippet (pi)
  });
});
