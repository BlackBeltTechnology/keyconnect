// WP-kpi L3: metrics tabs over the KPI API shapes (tasks 9.39-9.45). /api/web/* from the shared mock (`mockApi`),
// shaped as keyconnect-api answers them (server-side scope and usable-model filtering are covered at L1/L2).
import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";
import { mockApi } from "./web-api";

const M1 = "anthropic/claude-sonnet-4-5";
const M9 = "openai/o9-preview";
const meta = (q: Record<string, string>, extra = {}) => ({ scope: q.scope, range: q.range, bucket_s: 900, start: "", end: "", no_group: false, ...extra });
const scopes = (page: Page) => page.locator('[data-action="metrics-scope"]');
const pageErrors = (page: Page) => { const errs: string[] = []; page.on("pageerror", (e) => errs.push(String(e))); return errs; };
const OTHER_TOOLS = /grafana|prometheus|kibana|metabase|datadog|litellm|gateway\.|kcadmin\.|\/ui(\/|$)/i;

test("9.39 F303 member opens /metrics?scope=all: only Me and My group, no other group's rows, no error", async ({ page }) => {
  const errs = pageErrors(page);
  const mock = await mockApi(page);
  await page.goto("/metrics?scope=all");
  await expect(page.locator("main h1")).toHaveText("Overview");
  await expect(page.getByText("Ben Ortiz").or(page.getByText("1,906")).first()).toBeVisible();
  await expect(scopes(page)).toHaveText(["Me", "My group (platform)"]);
  expect(mock.state.calls.filter((c) => c.includes("/api/web/kpi/") && /scope=all|group_id=/.test(c))).toEqual([]);
  await expect(page.locator("main")).not.toContainText(/\bdata\b's|All groups/);
  expect(errs).toEqual([]);
});

test("9.40 F304 admin without a group: My group says You have no group, All groups shows data, no other metrics tool", async ({ page }) => {
  const mock = await mockApi(page, { me: { is_admin: true, group: null, group_state: "none" } });
  await page.goto("/metrics");
  await scopes(page).filter({ hasText: "My group" }).click();
  await expect(page.getByText("You have no group")).toBeVisible();
  await scopes(page).filter({ hasText: "All groups" }).click();
  await expect(page.getByText("You have no group")).toHaveCount(0);
  await expect(page.locator("main")).toContainText("1,906");
  expect(mock.state.calls).toContain("GET /api/web/kpi/overview?scope=all&range=24h");
  const hrefs = await page.locator("a[href]").evaluateAll((as) => as.map((a) => a.getAttribute("href") || ""));
  expect(hrefs.filter((h) => OTHER_TOOLS.test(h))).toEqual([]);
});

test("9.41 F305 Performance: M1 row with index, speed, first token and attribution link; M9 not shown", async ({ page }) => {
  await mockApi(page, {
    performance: (q: Record<string, string>) => ({ status: 200, body: { meta: meta(q), latency_p50_ms: 1800, latency_p95_ms: 5000, ttft_p50_ms: 600,
      ttft_p95_ms: 2000, output_speed_p50_tps: 80, latency_over_time: [], ttft_over_time: [],
      models: [{ model: M1, ttft_p50_ms: 690, ttft_p95_ms: 2200, latency_p50_ms: 1920, output_speed_p50_tps: 78, room: [] }] } }),
    "model-insight": { fetched_at: "2025-11-17T10:00:00Z", attribution: "Data from Artificial Analysis", attribution_url: "https://artificialanalysis.ai",
      models: [{ model: M1, intelligence_index: 63, median_speed_tps: 71, median_ttft_s: 1.9, price_input_per_mtok: 3, price_output_per_mtok: 15 }] },
  });
  await page.goto("/metrics/performance");
  const row = page.locator("tbody tr").filter({ hasText: M1 });
  await expect(row).toContainText("Intelligence index 63");
  await expect(row).toContainText("71 tok/s");
  await expect(row).toContainText("first token 1.90 s");
  const link = page.getByRole("link", { name: "Data from Artificial Analysis" });
  await expect(link).toHaveAttribute("href", "https://artificialanalysis.ai");
  await expect(page.locator("main")).not.toContainText(M9);
});

test("9.42 F306 Reliability with gateway retry off: no failover count element", async ({ page }) => {
  await mockApi(page, {
    reliability: (q: Record<string, string>) => ({ status: 200, body: { meta: meta(q), success_rate: 0.98, errors: 4, failover_count: null,
      sticky_rate: 0.9, accounts_in_cooldown: 0, errors_over_time: [] } }),
  });
  await page.goto("/metrics/reliability");
  await expect(page.locator("main")).toContainText("98.0");
  await expect(page.locator("main")).not.toContainText(/fail(ed)? over/i);
});

test("9.43 F307 Accounts: stale snapshot shows Usage unknown, shared use paused, no %, no fee line", async ({ page }) => {
  const stale = { window: "5h", used_pct: null, reset_at: null, owner_pct: 0, gifts_pct: 0, group_pct: 0, outside_pct: 0 };
  await mockApi(page, {
    accounts: (q: Record<string, string>) => ({ status: 200, body: { meta: meta(q), accounts: [{ id: "a-1", label: "Ana's Claude Max",
      owner: { user_id: "u-ana", name: "Ana Lima" }, plan: "subscription_window", status: "active", windows: [stale],
      spend_7d_usd: null, weekly_budget_usd: null, value_this_month_usd: 12.5, fee_usd: null }] } }),
  });
  await page.goto("/metrics/accounts");
  const row = page.locator("tbody tr").filter({ hasText: "Ana's Claude Max" });
  await expect(row).toContainText("Usage unknown, shared use paused");
  await expect(row).not.toContainText("%");
  await expect(row).not.toContainText(/\bfee\b/i);
});

test("9.44 F314 Overview: $0 previous period and 0 requests render '-', never NaN, Infinity or +100%", async ({ page }) => {
  const over = (requests: number) => (q: Record<string, string>) => ({ status: 200, body: { meta: meta(q), requests,
    success_rate: requests ? 1 : null, total_tokens: requests * 100, cache_share: null, cost_usd: requests ? 3 : 0, cost_change_pct: null,
    ttft_p50_ms: null, ttft_p95_ms: null, requests_over_time: [], cost_over_time: [], top_models: [], top_people: null } });
  const bad = /NaN|Infinity|\+100%/;
  let requests = 5;
  await mockApi(page, { overview: (q: Record<string, string>) => over(requests)(q), reliability: (q: Record<string, string>) => ({ status: 200,
    body: { meta: meta(q), success_rate: requests ? 1 : null, errors: 0, failover_count: 0, sticky_rate: null, accounts_in_cooldown: 0, errors_over_time: [] } }) });
  await page.goto("/metrics");
  const costTile = page.locator(".panel").filter({ hasText: "Cost at list price" });
  await expect(costTile).toContainText("- vs previous period");
  expect(await page.content()).not.toMatch(bad);
  // a range with 0 requests: success rate is null; the web client's empty state (E430) stands in for the tiles
  requests = 0;
  for (const path of ["/metrics", "/metrics/reliability"]) {
    await page.goto(path);
    await expect(page.getByText("No requests in this time range")).toBeVisible();
    expect(await page.content()).not.toMatch(bad);
  }
});

test("9.45 F315 Performance: two accounts serving one model show 30% and 10%, never 40%", async ({ page }) => {
  await mockApi(page, {
    performance: (q: Record<string, string>) => ({ status: 200, body: { meta: meta(q), latency_p50_ms: 1800, latency_p95_ms: 5000, ttft_p50_ms: 600,
      ttft_p95_ms: 2000, output_speed_p50_tps: 80, latency_over_time: [], ttft_over_time: [],
      models: [{ model: M1, ttft_p50_ms: 690, ttft_p95_ms: 2200, latency_p50_ms: 1920, output_speed_p50_tps: 78,
        room: [{ account_id: "a-1", label: "Ana's Claude Max", room: 30, unit: "pct" }, { account_id: "a-2", label: "Ben's Claude Pro", room: 10, unit: "pct" }] }] } }),
  });
  await page.goto("/metrics/performance");
  const row = page.locator("tbody tr").filter({ hasText: M1 });
  await expect(row).toContainText("Ana's Claude Max: 30%");
  await expect(row).toContainText("Ben's Claude Pro: 10%");
  await expect(row).not.toContainText("40%");
});
