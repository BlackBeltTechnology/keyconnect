import { defineConfig, devices } from "@playwright/test";

// L3 on the BUILT KeyConnect plugin (server/web dist/kc-plugin) with a fake plugin API (plugin-fake.ts); no stack.
// Build first: npm run build --prefix server/web. Run:
//   npx --prefix tests/e2e playwright test -c tests/e2e/plugin-built.config.ts
export default defineConfig({
  testDir: ".",
  testMatch: /plugin-built\.spec\.ts$/,
  fullyParallel: true,
  use: { trace: "retain-on-failure" },
  projects: [
    { name: "desktop-light", use: { viewport: { width: 1440, height: 900 }, colorScheme: "light" } },
    { name: "desktop-dark", use: { viewport: { width: 1440, height: 900 }, colorScheme: "dark" } },
    { name: "phone", use: { ...devices["iPhone 13"], browserName: "chromium", colorScheme: "light" } },
  ],
});
