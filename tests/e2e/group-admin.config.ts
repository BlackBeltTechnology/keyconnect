import { defineConfig, devices } from "@playwright/test";
import { FAST, WORKERS, local } from "./speed";

// L3 on the built web client's group admin pages, invitation card and join page with the shared mock API (`mockApi`):
// the build served by `vite preview`, no stack (change group-admins-and-admin-plugin, tasks 5.x, 6.14, 8.1, 8.13).
// Run: npx --prefix tests/e2e playwright test -c tests/e2e/group-admin.config.ts
const PORT = Number(process.env.KC_GROUP_PORT ?? 5197);
process.env.KC_BASE_URL = `http://localhost:${PORT}`; // read by web-api.ts in the workers
export default defineConfig({
  testDir: ".",
  testMatch: /group-admin\.spec\.ts$/,
  fullyParallel: true,
  workers: WORKERS,
  webServer: {
    command: `npm run build --prefix ../../server/web && npx --prefix ../../server/web vite preview ../../server/web --port ${PORT} --strictPort`,
    url: `http://localhost:${PORT}/`,
    reuseExistingServer: true,
  },
  use: { baseURL: `http://localhost:${PORT}`, ...FAST },
  projects: local([
    { name: "desktop-light", use: { viewport: { width: 1440, height: 900 }, colorScheme: "light" } },
    { name: "desktop-dark", use: { viewport: { width: 1440, height: 900 }, colorScheme: "dark" } },
    { name: "phone", use: { ...devices["iPhone 13"], browserName: "chromium", colorScheme: "light" } },
  ], "desktop-dark", "phone"),
});
