import { defineConfig, devices } from "@playwright/test";
import { FAST, WORKERS, local } from "./speed";

// L3 on the BUILT KeyConnect plugin (server/web dist/kc-plugin) with a fake plugin API (plugin-fake.ts); no stack.
// Build first: npm run build --prefix server/web. Run:
//   npx --prefix tests/e2e playwright test -c tests/e2e/plugin-built.config.ts
export default defineConfig({
  testDir: ".",
  testMatch: /plugin-built\.spec\.ts$/,
  fullyParallel: true,
  workers: WORKERS,
  use: { ...FAST },
  // 375 / 768 / 1440 in light and dark (task 8.8: axe WCAG 2.2 AA with 0 violations at each)
  projects: local([
    { name: "desktop-light", use: { viewport: { width: 1440, height: 900 }, colorScheme: "light" } },
    { name: "desktop-dark", use: { viewport: { width: 1440, height: 900 }, colorScheme: "dark" } },
    { name: "tablet-light", use: { viewport: { width: 768, height: 1024 }, colorScheme: "light" } },
    { name: "tablet-dark", use: { viewport: { width: 768, height: 1024 }, colorScheme: "dark" } },
    { name: "phone-light", use: { ...devices["iPhone 13"], viewport: { width: 375, height: 812 }, browserName: "chromium", colorScheme: "light" } },
    { name: "phone-dark", use: { ...devices["iPhone 13"], viewport: { width: 375, height: 812 }, browserName: "chromium", colorScheme: "dark" } },
  ], "desktop-dark", "tablet-light", "phone-dark"),
});
