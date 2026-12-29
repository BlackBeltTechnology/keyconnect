import { defineConfig, devices } from "@playwright/test";
import { FAST, WORKERS, local } from "./speed";

// L3 on the admin-surfaces mock (openspec change group-admins-and-admin-plugin): the LiteLLM admin plugin, the group
// admin pages and the join page, served statically. No stack. Run:
//   npx --prefix tests/e2e playwright test -c tests/e2e/admin-mock.config.ts
const PORT = Number(process.env.KC_ADMIN_MOCK_PORT ?? 5198);
export default defineConfig({
  testDir: ".",
  testMatch: /admin-mock\.spec\.ts$/,
  fullyParallel: true,
  workers: WORKERS,
  webServer: {
    command: `python3 -m http.server ${PORT} --bind 127.0.0.1 --directory ../../mockups/admin-surfaces`,
    url: `http://127.0.0.1:${PORT}/plugin.html`,
    reuseExistingServer: true,
  },
  use: { baseURL: `http://127.0.0.1:${PORT}/`, ...FAST },
  projects: local([
    { name: "desktop-light", use: { viewport: { width: 1440, height: 900 }, colorScheme: "light" } },
    { name: "desktop-dark", use: { viewport: { width: 1440, height: 900 }, colorScheme: "dark" } },
    { name: "phone", use: { ...devices["iPhone 13"], browserName: "chromium", colorScheme: "light" } },
  ], "desktop-dark", "phone"),
});
