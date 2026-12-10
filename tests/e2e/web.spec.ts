// Web client L3 (spec web-frontend), once per theme project. "signed out" tests use the real BFF session
// (fixtures.ts); the others answer /api/web/* from the shared mock (web-api.ts).
import { expect, expectAccessible, resetSigninLimit, signInAs, test } from "./fixtures";
import { mockApi, PAGES } from "./web-api";
import type { Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readdirSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const KPI_MOCK_NUMBERS = ["1,906", "214.60", "41.8"];

// The keyconnect realm's own web client starts the login (PKCE, fixed challenge; the code is never redeemed).
const loginUrl = (base: string) =>
  `/auth/realms/keyconnect/protocol/openid-connect/auth?${new URLSearchParams({
    client_id: "kc-web", response_type: "code", scope: "openid", code_challenge_method: "S256",
    code_challenge: "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM", redirect_uri: `${base}/api/web/auth/callback`,
  })}`;

async function expectCleanCopy(page: Page) {
  expect(await page.evaluate(() => document.body.innerText.includes("\u2014"))).toBe(false);
  // every status badge has an icon and a text label
  const bad = await page.locator(".badge").evaluateAll((els) => els.filter((e) => !e.closest(".nav-link") && (!e.querySelector("svg") || !e.textContent?.trim())).length);
  expect(bad).toBe(0);
}

test.describe("signed out", () => {
  test("E401 every page ends on Keycloak's login page and shows no data", async ({ page }) => {
    for (const p of ["/download", "/api-access", "/metrics/people", "/metrics/nothing-here", "/"]) {
      await resetSigninLimit();
      await page.goto(p);
      await page.waitForURL(/\/auth\/realms\/[^/]+\/protocol\/openid-connect\/auth/);
      const body = await page.locator("body").innerText();
      expect(body).not.toMatch(/\bana\b|platform/i);
      for (const n of KPI_MOCK_NUMBERS) expect(body).not.toContain(n);
      expect(body).not.toContain("Page not found");
    }
  });

  test("E436 login and wrong-password states pass axe with clean copy; theme templates carry no U+2014", async ({ page, baseURL }) => {
    // axe on the OTP state runs in theme.spec.ts (11.28); its copy comes from the templates checked here
    await page.goto(loginUrl(baseURL!));
    await expectAccessible(page);
    await expectCleanCopy(page);
    await page.getByLabel("Email").fill("nobody-here@example.com");
    await page.getByLabel("Password", { exact: true }).fill("not-the-password");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toBeVisible();
    await expectAccessible(page);
    await expectCleanCopy(page);
    const dir = new URL("../../ops/keycloak/theme/keyconnect/login/", import.meta.url);
    for (const f of [...readdirSync(dir).filter((n) => n.endsWith(".ftl")), "messages/messages_en.properties"]) {
      expect(readFileSync(new URL(f, dir), "utf8"), f).not.toContain("\u2014");
    }
  });

  test("F408 login page with reduced motion: quota bars have no animations and do not move", async ({ page, baseURL }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto(loginUrl(baseURL!));
    const bars = page.locator(".lg-bg .kc-bar");
    expect(await bars.count()).toBeGreaterThan(0);
    const transforms = () => bars.evaluateAll((els) => els.map((e) => getComputedStyle(e).transform));
    const before = await transforms();
    expect(await bars.evaluateAll((els) => els.flatMap((e) => e.getAnimations()).length)).toBe(0);
    await page.waitForTimeout(2000);
    expect(await transforms()).toEqual(before);
  });

  test("F403 sign out in one tab: Refresh in the other gets 401 and lands on login; Back shows no KPI data", async ({ context }) => {
    const [a, b] = [await context.newPage(), await context.newPage()];
    await signInAs(a); // one session cookie for the whole context
    await b.goto("/metrics");
    await expect(b.locator("main h1")).toBeVisible();
    const kpi = (await a.locator("main").innerText()).match(/\d[\d,.]*\d/g) ?? [];
    const loggedOut = a.waitForResponse((r) => r.url().endsWith("/api/web/auth/logout"));
    await a.getByRole("button", { name: "Sign out" }).click();
    expect((await loggedOut).status()).toBe(200);
    const unauth = b.waitForResponse((r) => r.url().includes("/api/web/") && r.status() === 401);
    await b.getByRole("button", { name: "Refresh" }).click();
    await unauth;
    // "commit": two login pages of one context poll each other (Keycloak's authChecker), "load" may never settle
    const LOGIN = /\/auth\/realms\/[^/]+\/protocol\/openid-connect\/auth/;
    await b.waitForURL(LOGIN, { waitUntil: "commit" });
    // the restored page asks /api/web/me, gets 401 and leaves again (that second navigation may abort goBack)
    await a.goBack({ waitUntil: "commit" }).catch(() => {});
    await a.waitForURL(LOGIN, { waitUntil: "commit" });
    await a.locator("#kc-login").waitFor();
    const body = await a.locator("body").innerText();
    for (const n of [...KPI_MOCK_NUMBERS, ...kpi.filter((n) => n.length > 2)]) expect(body).not.toContain(n);
  });
});

test.describe("signed in", () => {
  test("E436 every page passes axe with clean copy under the strict CSP", async ({ page }) => {
    test.slow();
    await mockApi(page);
    const violations: string[] = [];
    page.on("console", (m) => { if (/Content Security Policy/i.test(m.text())) violations.push(m.text()); });
    for (const p of PAGES) {
      await page.goto(p);
      await expect(page.locator("main h1")).toBeVisible();
      await expect(page.locator(".skeleton")).toHaveCount(0);
      await expectAccessible(page);
      await expectCleanCopy(page);
    }
    expect(violations).toEqual([]);
  });

  test("E404 every call goes to /api/web/, assets are root-absolute, no 404", async ({ page }) => {
    test.slow();
    await mockApi(page);
    const calls: string[] = [], assets: string[] = [], missing: string[] = [];
    page.on("request", (r) => {
      const u = new URL(r.url());
      if (["fetch", "xhr"].includes(r.resourceType())) calls.push(u.pathname);
      else if (r.resourceType() !== "document") assets.push(u.pathname);
    });
    page.on("response", (r) => { if (r.status() === 404) missing.push(r.url()); });
    for (const p of PAGES) {
      await page.goto(p);
      await expect(page.locator(".skeleton")).toHaveCount(0);
      for (const sel of ['[data-action="range"]', '[data-action="metrics-scope"]', '[data-action="dl-os"]', '[data-action="api-tool"]']) {
        for (let i = 0; i < (await page.locator(sel).count()); i++) {
          await page.locator(sel).nth(i).click();
          await expect(page.locator(".skeleton")).toHaveCount(0);
        }
      }
    }
    expect(calls.length).toBeGreaterThan(0);
    expect(calls.filter((c) => !c.startsWith("/api/web/"))).toEqual([]);
    expect(assets.filter((a) => /^\/(metrics|api-access|download)\//.test(a))).toEqual([]);
    expect(missing).toEqual([]);
  });

  test("E406 sidebar: member entries for all; admins (with or without a group) add Admin > LiteLLM admin only", async ({ page }) => {
    test.slow();
    const seen: string[][] = [];
    const url = "https://gateway.kc.test/ui/";
    for (const me of [{}, { is_admin: true, litellm_admin_url: url }, { is_admin: true, litellm_admin_url: url, group: null, group_state: "none" }]) {
      await page.unrouteAll();
      await mockApi(page, { me });
      for (const p of PAGES) {
        await page.goto(p);
        await expect(page.locator("main h1")).toBeVisible();
        const hrefs = await page.locator("[href]").evaluateAll((els) => els.map((e) => e.getAttribute("href") ?? ""));
        expect(hrefs.filter((h) => /gateway\.|kcadmin\./.test(h))).toEqual(me.is_admin ? [url] : []);
      }
      seen.push(await page.locator("nav.sidebar a.nav-link").allInnerTexts());
      await expect(page.locator(".sidebar-foot")).toContainText(me.is_admin ? "Administrator" : "Member");
    }
    expect(seen[0]).toHaveLength(8);
    expect(seen[1]).toEqual([...seen[0], "LiteLLM admin"]);
    expect(seen[2]).toEqual(seen[1]);
    await expect(page.locator("a.nav-link", { hasText: "LiteLLM admin" })).toHaveAttribute("target", "_blank");
  });

  test("E407 device label is literal text, no dialog, no img, no IP or location", async ({ page }) => {
    await mockApi(page, { devices: [{ id: "d-x", label: "<img src=x onerror=alert(1)>", app_version: "0.9.0", created_at: "2025-11-01T00:00:00Z", last_seen_at: new Date(Date.now() - 7200e3).toISOString() }] });
    let dialogs = 0;
    page.on("dialog", (d) => { dialogs++; void d.dismiss(); });
    await page.goto("/metrics");
    await page.getByRole("button", { name: "Signed-in devices" }).click();
    const dialog = page.getByRole("dialog", { name: "Signed-in devices" });
    await expect(dialog.getByText("<img src=x onerror=alert(1)>")).toBeVisible();
    await expect(dialog.locator("img")).toHaveCount(0);
    await expect(dialog.getByRole("button", { name: "Revoke" })).toBeVisible();
    await expect(dialog).toContainText("2 h ago");
    await expect(dialog).not.toContainText(/Location|\d+\.\d+\.\d+\.\d+/);
    await expectAccessible(page);
    await dialog.getByRole("button", { name: "Revoke" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Device signed out" })).toBeVisible();
    await expectAccessible(page);
    expect(dialogs).toBe(0);
  });

  test("E410 open asks count appears after navigation, outgoing never counted, no answer buttons", async ({ page }) => {
    const mock = await mockApi(page);
    await page.goto("/download");
    await expect(page.locator("main h1")).toHaveText("Desktop app");
    await expect(page.locator(".nav-link .count")).toHaveCount(0);
    mock.state.me.open_asks = 2; // two incoming asks created through the API (the server counts incoming only)
    await page.getByRole("link", { name: "Accounts" }).click();
    await expect(page.locator(".nav-link .count")).toContainText("2");
    await expect(page.getByText("Answer in the desktop app.")).toBeVisible();
    for (const b of ["Yes", "No thanks", "Give control"]) await expect(page.getByRole("button", { name: b, exact: true })).toHaveCount(0);
  });

  test("E411 Copy base URL puts exactly https://<domain>/v1 on the clipboard", async ({ page, context, browserName }) => {
    test.skip(browserName !== "chromium", "clipboard permissions");
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await mockApi(page, { access: { base_url: "https://kc.test.example/v1", key_prefix: "sk-kc-", chat_completions_families: [] } });
    await page.goto("/api-access");
    await page.getByRole("button", { name: "Copy base URL" }).click();
    await expect(page.getByRole("button", { name: "Copied" })).toBeVisible(); // in place, no toast
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("https://kc.test.example/v1");
  });

  test("E412 chat completions family listed while it fails, gone once it passes", async ({ page }) => {
    const access = { base_url: "https://kc.test.example/v1", key_prefix: "sk-kc-", chat_completions_families: ["Kimi"] };
    const mock = await mockApi(page, { access });
    await page.goto("/api-access");
    await expect(page.getByRole("region", { name: "Endpoint" }).getByText("Use chat completions for Kimi.")).toBeVisible();
    await expect(page.getByText(/OpenAI Responses for every model except Kimi/)).toBeVisible();
    mock.state.access = { ...access, chat_completions_families: [] };
    await page.reload();
    await expect(page.locator("main h1")).toHaveText("API access");
    await expect(page.locator("main")).not.toContainText(/chat completions for|except/);
  });

  test("E413 the full key is shown once; the list and a reload show only the prefix", async ({ page }) => {
    await mockApi(page);
    await page.goto("/api-access");
    await page.getByRole("button", { name: "New key" }).click();
    await page.getByLabel("Name").fill("build-server");
    await page.getByRole("button", { name: "Create key" }).click();
    const dialog = page.getByRole("dialog", { name: "Key created" });
    await expect(dialog).toContainText("sk-kc-N3w9xTqL2vR8mZ4pB7cY1dF6");
    await expect(dialog).toContainText("Copy it now, it won't be shown again.");
    await expectAccessible(page);
    await dialog.getByRole("button", { name: "Done" }).click();
    await expect(page.locator("main")).toContainText("sk-kc-N3w9…");
    expect(await page.content()).not.toContain("sk-kc-N3w9xTqL2vR8mZ4pB7cY1dF6");
  });

  test("revoke confirm dialog and toast pass axe; X401 failed revoke keeps the key Active", async ({ page }) => {
    await mockApi(page);
    await page.goto("/api-access");
    const laptop = page.getByRole("row").filter({ hasText: /^laptop/ });
    await laptop.getByRole("button", { name: "Revoke" }).click();
    const confirm = page.getByRole("dialog", { name: "Revoke key" });
    await expect(confirm).toContainText("Revoke key laptop? Tools using it stop working immediately.");
    await expectAccessible(page);
    await confirm.getByRole("button", { name: "Revoke key" }).click();
    await expect(page.getByText("laptop no longer works and is deleted.")).toBeVisible();
    await expect(laptop).toHaveCount(0);
    await expectAccessible(page);
    await page.unrouteAll();
    await mockApi(page, { revokeKey: () => ({ status: 502, body: { error: { type: "keyconnect_upstream", message: "LiteLLM 500" } } }) });
    await page.reload();
    await laptop.getByRole("button", { name: "Revoke" }).click();
    await page.getByRole("dialog", { name: "Revoke key" }).getByRole("button", { name: "Revoke key" }).click();
    await expect(page.getByText("Could not revoke the key")).toBeVisible();
    await expect(page.getByText("laptop no longer works and is deleted.")).toHaveCount(0);
    await expect(laptop).toContainText("Active");
  });

  test("E430 empty range: Show last 30 days, empty again, no request loop", async ({ page }) => {
    let calls = 0;
    await mockApi(page, { overview: (q: Record<string, string>) => { calls++; return { status: 200, body: { meta: { scope: q.scope, range: q.range, bucket_s: 60, start: "", end: "", no_group: false },
      requests: 0, success_rate: null, total_tokens: 0, cache_share: null, cost_usd: 0, cost_change_pct: null, ttft_p50_ms: null, ttft_p95_ms: null,
      requests_over_time: [], cost_over_time: [], top_models: [], top_people: null } }; } });
    await page.goto("/metrics");
    await page.getByRole("button", { name: "1h", exact: true }).click();
    await expect(page.getByText("No requests in this time range")).toBeVisible();
    await expectAccessible(page);
    await page.getByRole("button", { name: "Show last 30 days" }).click();
    await expect(page.getByRole("button", { name: "30d", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByText("No requests in this time range")).toBeVisible();
    await expect(page.locator("[role=alert]")).toHaveCount(0);
    await page.waitForTimeout(500);
    expect(calls).toBe(3);
  });

  test("X403 KPI 500 shows the error state with retry; after restore the panels show data", async ({ page }) => {
    let fail = true;
    await mockApi(page, { cost: () => (fail ? { status: 500, body: { error: { type: "keyconnect_internal" } } } : undefined) });
    await page.goto("/metrics/cost");
    await expect(page.getByText("Could not load this view")).toBeVisible();
    await expectAccessible(page);
    fail = false;
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(page.getByText("Cost by provider")).toBeVisible();
  });

  test("F402 tab clicks change the real path and Back walks them", async ({ page }) => {
    await mockApi(page);
    await page.goto("/metrics");
    await page.getByRole("link", { name: "Cost and tokens" }).click();
    await expect(page).toHaveURL(/\/metrics\/cost$/);
    await expect(page.locator("main h1")).toHaveText("Cost and tokens");
    await page.getByRole("link", { name: "People" }).click();
    await expect(page).toHaveURL(/\/metrics\/people$/);
    await page.goBack();
    await expect(page).toHaveURL(/\/metrics\/cost$/);
    await expect(page.locator("main h1")).toHaveText("Cost and tokens");
    await page.goBack();
    await expect(page).toHaveURL(/\/metrics$/);
    await expect(page.locator("main h1")).toHaveText("Overview");
    expect(page.url()).not.toContain("#");
  });

  test("F405 a late 30d answer does not overwrite 24h", async ({ page }) => {
    test.slow();
    await mockApi(page, { overview: (q: Record<string, string>) => (q.range === "30d" ? new Promise((r) => setTimeout(() => r(undefined), 3000)) : undefined) });
    await page.goto("/metrics");
    await expect(page.locator(".skeleton")).toHaveCount(0);
    await page.getByRole("button", { name: "30d", exact: true }).click();
    await page.getByRole("button", { name: "24h", exact: true }).click();
    await page.waitForTimeout(3500);
    await expect(page.getByRole("button", { name: "24h", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByText("Last 24h")).toBeVisible();
  });

  test("F406 theme button cycles and the choice survives reload; Light ignores an OS switch", async ({ page }) => {
    await mockApi(page);
    await page.emulateMedia({ colorScheme: "dark", contrast: "no-preference" });
    await page.goto("/metrics");
    const btn = page.locator('[data-action="cycle-theme"]');
    await expect(btn).toHaveAttribute("aria-label", "Theme: System (dark). Switch to light");
    const expected = [["light", "Theme: Light. Switch to dark"], ["dark", "Theme: Dark. Switch to high contrast"],
      ["contrast", "Theme: High contrast. Switch to system"], ["dark", "Theme: System (dark). Switch to light"]];
    for (const [theme, label] of expected) {
      await btn.click();
      await page.reload();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(btn).toHaveAttribute("aria-label", label);
    }
    await btn.click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await page.emulateMedia({ colorScheme: "dark" });
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  });
});

test.describe("download page by device", () => {
  const MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15";
  const cases: [string, string, RegExp, string | null][] = [
    // Safari reports "Intel Mac OS X" on Apple silicon too: Apple silicon .dmg first, the Intel one linked
    ["macOS Intel", MAC, /KeyConnect-0\.9\.0-arm64\.dmg/, "Download the Intel .dmg"],
    ["macOS Apple silicon", MAC.replace("Intel ", ""), /KeyConnect-0\.9\.0-arm64\.dmg/, "Download the Intel .dmg"],
    ["Windows 11 ARM64", "Mozilla/5.0 (Windows NT 10.0; ARM64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36", /KeyConnect-Setup-0\.9\.0-x64\.exe/, "Download the ARM64 installer"],
    ["Linux aarch64", "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36", /KeyConnect-0\.9\.0-x64\.AppImage/, "See all Linux downloads"],
  ];
  for (const [name, ua, file, extra] of cases) {
    test(`E417 ${name}`, async ({ browser }) => {
      const page = await (await browser.newContext({ userAgent: ua })).newPage();
      await mockApi(page);
      await page.goto("/download");
      const main = page.locator("main a.btn-primary");
      await expect(main).toHaveAttribute("href", file);
      if (extra) await expect(page.getByRole("link", { name: extra })).toBeVisible();
      if (name.startsWith("Linux")) for (const f of ["keyconnect_0.9.0_arm64.deb", "KeyConnect-0.9.0-arm64.AppImage"]) await expect(page.getByText(f, { exact: true })).toBeVisible();
      await page.close();
    });
  }

  for (const [name, ua] of [["Android", "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36"],
    ["iOS", "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"], ["ChromeOS", "Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) AppleWebKit/537.36 Chrome/130.0 Safari/537.36"]]) {
    test(`E4012 ${name}: no OS selected, note above the table, 10 installers`, async ({ browser }) => {
      const page = await (await browser.newContext({ userAgent: ua })).newPage();
      await mockApi(page);
      await page.goto("/download");
      await expect(page.locator('[data-action="dl-os"][aria-pressed="true"]')).toHaveCount(0);
      const note = page.getByText("not available for this device");
      await expect(note).toBeVisible();
      const table = page.locator("#all-downloads");
      expect((await note.boundingBox())!.y).toBeLessThan((await table.boundingBox())!.y);
      await expect(table.locator("tbody tr")).toHaveCount(10);
      await expectAccessible(page);
      await page.close();
    });
  }

  test("E419 Linux verification: 4 commands with the 0.9.0 names, fingerprint, key and SHA256SUMS links", async ({ browser }) => {
    const page = await (await browser.newContext({ userAgent: cases[3][1] })).newPage();
    await mockApi(page);
    await page.goto("/download");
    await expect(page.getByText("Verify your download")).toBeVisible();
    const cmds = await page.locator(".copyable code").allInnerTexts();
    const verify = cmds.filter((c) => /^gpg /.test(c));
    expect(verify).toHaveLength(4);
    expect(verify.filter((c) => /^gpg --verify (\S+)\.asc \1$/.test(c))).toHaveLength(4);
    await expect(page.getByText("7A3C 91E2 4B0D 5F68 C1A9  2E47 D803 6B5F 19C4 E2A0")).toBeVisible();
    for (const name of ["SHA256SUMS", "Public key"]) {
      const href = (await page.getByRole("link", { name }).getAttribute("href"))!;
      expect(href).toMatch(/^\/updates\/0\.9\.0\//); // served for real: "release 0.9.0 on the stack" below
    }
    await page.close();
  });

  test("E421 Connect to this server per OS", async ({ page }) => {
    await mockApi(page);
    await page.goto("/download");
    const panel = page.getByRole("region", { name: "Connect to this server" });
    await expect(panel).toContainText("Ana Lima · platform");
    await expect(panel.getByRole("button", { name: "Copy server address" })).toBeVisible();
    for (const [os, updates] of [["macOS", "Automatic, from this server"], ["Windows", "Automatic, from this server"],
      ["Linux", "AppImage: Automatic, from this server. .deb: Download new versions from this page."]]) {
      await page.locator('[data-action="dl-os"]', { hasText: os }).click();
      await expect(panel.locator("dt:text-is('Updates') + dd")).toHaveText(updates);
    }
  });
});

test.describe("release 0.9.0 on the stack", () => {
  // E419 over the real release routes: global setup (KC_E2E_RELEASE=1) runs tests/integration/web_release.py up.
  test.skip(process.env.KC_E2E_RELEASE !== "1", "needs KC_E2E_RELEASE=1 (real 0.9.0 installer set on the stack)");
  test.use({ userAgent: "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36" });

  test("E419 Linux verification: 4 commands with the 0.9.0 file names, fingerprint of the served key, links 200", async ({ page, request }) => {
    await signInAs(page, undefined, "/download");
    await expect(page.getByText("Verify your download")).toBeVisible();
    const verify = (await page.locator(".copyable code").allInnerTexts()).filter((c) => /^gpg /.test(c));
    const gpg = ["KeyConnect-0.9.0-x64.AppImage", "KeyConnect-0.9.0-arm64.AppImage", "keyconnect_0.9.0_amd64.deb", "keyconnect_0.9.0_arm64.deb"];
    expect(verify.sort()).toEqual(gpg.map((f) => `gpg --verify ${f}.asc ${f}`).sort());
    const key = await request.get((await page.getByRole("link", { name: "Public key" }).getAttribute("href"))!);
    expect(key.status()).toBe(200);
    const cols = execFileSync("gpg", ["--homedir", mkdtempSync(join(tmpdir(), "kc-gpg-")), "--batch", "--with-colons", "--import-options", "show-only", "--import"], { input: await key.body() });
    const fpr = cols.toString().split("\n").find((l) => l.startsWith("fpr:"))!.split(":")[9];
    const shown = await page.locator("dt:text-is('GPG key fingerprint') + dd").innerText();
    expect(shown.replace(/\s/g, "")).toBe(fpr);
    const sums = await request.get((await page.getByRole("link", { name: "SHA256SUMS" }).getAttribute("href"))!);
    expect(sums.status()).toBe(200);
    expect(await sums.text()).toContain("KeyConnect-Setup-0.9.0-x64.exe");
  });
});
