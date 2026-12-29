import { defineConfig } from "@playwright/test";
import { FAST, WORKERS } from "./speed";

// L3 on the desktop-relogin mock (openspec change group-admins-and-admin-plugin, task 9.11): "Sign in again" on the
// account row, served statically. No stack. Run:
//   npx --prefix tests/e2e playwright test -c tests/e2e/desktop-relogin-mock.config.ts
const PORT = Number(process.env.KC_RELOGIN_MOCK_PORT ?? 5196);
export default defineConfig({
  testDir: ".",
  testMatch: /desktop-relogin-mock\.spec\.ts$/,
  fullyParallel: true,
  workers: WORKERS,
  webServer: {
    command: `python3 -m http.server ${PORT} --bind 127.0.0.1 --directory ../../mockups/desktop-relogin`,
    url: `http://127.0.0.1:${PORT}/index.html`,
    reuseExistingServer: true,
  },
  use: { baseURL: `http://127.0.0.1:${PORT}/`, ...FAST, viewport: { width: 1440, height: 900 } },
});
