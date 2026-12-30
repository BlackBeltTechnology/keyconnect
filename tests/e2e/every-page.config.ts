import { defineConfig } from "@playwright/test";
import { FAST, WORKERS } from "./speed";

// Every page of the web client and of the plugin with each data set (every-page.spec.ts), on the built files with fake
// APIs; no stack. Run: npx --prefix tests/e2e playwright test -c tests/e2e/every-page.config.ts
const PORT = Number(process.env.KC_EVERY_PORT ?? 5198);
process.env.KC_BASE_URL = `http://localhost:${PORT}`; // read by web-api.ts in the workers
export default defineConfig({
  testDir: ".",
  testMatch: /every-page\.spec\.ts$/,
  fullyParallel: true,
  workers: WORKERS,
  webServer: {
    command: `npm run build --prefix ../../server/web && npx --prefix ../../server/web vite preview ../../server/web --port ${PORT} --strictPort`,
    url: `http://localhost:${PORT}/`,
    reuseExistingServer: true,
  },
  use: { baseURL: `http://localhost:${PORT}`, ...FAST },
});
