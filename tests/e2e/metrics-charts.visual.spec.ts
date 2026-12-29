// Visual regression: the shared chart style on the Performance tab (plugin/ui/chart.jsx), sparse and dense data, light and
// dark (projects in visual.config.ts: Vite dev server + `mockApi`, no stack).
// - sparse: one 15-minute bucket with values among 96 empty ones (a fresh staging group) must draw a visible point
//   per series, seconds on the axis (no "0 ms"), and readable time ticks ("16:00", "Nov 17").
// - dense: the mock API's full 24h series, a line per model.
// Update baselines: npx --prefix tests/e2e playwright test -c tests/e2e/visual.config.ts metrics-charts --update-snapshots
import { expect, test, type Page } from "@playwright/test";
import { mockApi } from "./web-api";

test.use({ viewport: { width: 1440, height: 900 }, timezoneId: "UTC", locale: "en-US" });

const END = Date.UTC(2025, 10, 17, 12, 0, 0);
const series = (value: number | null, p95: number | null) =>
  Array.from({ length: 97 }, (_, i) => {
    const hit = i === 94;
    return { t: new Date(END - (96 - i) * 900e3).toISOString(), v: hit ? value : null, p95: hit ? p95 : null, partial: i === 96 };
  });
const sparse = (q: Record<string, string>) => ({ status: 200, body: {
  meta: { scope: q.scope, range: q.range, bucket_s: 900, start: "", end: "", no_group: false },
  latency_p50_ms: 3350, latency_p95_ms: 5260, ttft_p50_ms: 2580, ttft_p95_ms: 4070, output_speed_p50_tps: 96,
  latency_over_time: series(3350, 5260), ttft_over_time: series(2580, 4070),
  by_model: { latency: { "anthropic/claude-haiku-4-5": series(3350, 5260) }, ttft: {}, speed: {} },
  models: [{ model: "anthropic/claude-haiku-4-5", ttft_p50_ms: 2580, ttft_p95_ms: 4070, latency_p50_ms: 3350, output_speed_p50_tps: 96, room: [] }] } });

async function charts(page: Page) {
  await page.goto("/metrics/performance");
  const grid = page.locator('[data-island="performance"]');
  await expect(grid.locator('[data-slot="chart"] svg').first()).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  return grid;
}

test("performance charts, sparse data", async ({ page }) => {
  await mockApi(page, { performance: sparse });
  const grid = await charts(page);
  await expect(grid).not.toContainText("Not enough data yet");
  await expect(grid).toHaveScreenshot("performance-sparse.png");
});

test("performance charts, dense data", async ({ page }) => {
  await mockApi(page);
  const grid = await charts(page);
  await expect(grid).toHaveScreenshot("performance-dense.png");
});
