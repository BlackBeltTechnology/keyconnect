import { defineConfig } from "@playwright/test";

// Visual regression on fixed data: only the web dev server (Vite) with the shared mock API (`mockApi`), no stack.
// Run: npx --prefix tests/e2e playwright test -c tests/e2e/visual.config.ts
const PORT = Number(process.env.KC_VISUAL_PORT ?? 5199);
process.env.KC_BASE_URL = `http://localhost:${PORT}`; // read by web-api.ts in the workers
export default defineConfig({
  testDir: ".",
  testMatch: /\.visual\.spec\.ts$/,
  workers: 1,
  snapshotPathTemplate: "{testDir}/__screenshots__/{testFilePath}/{arg}-{projectName}{ext}",
  expect: { toHaveScreenshot: { maxDiffPixelRatio: 0.01, animations: "disabled" } },
  webServer: {
    command: `npm run dev --prefix ../../server/web -- --port ${PORT} --strictPort`,
    url: `http://localhost:${PORT}/`,
    reuseExistingServer: true,
  },
  use: { baseURL: `http://localhost:${PORT}` },
  projects: [
    { name: "light", use: { colorScheme: "light" } },
    { name: "dark", use: { colorScheme: "dark" } },
  ],
});
