import { defineConfig } from "@playwright/test";

// Visual regression on fixed data: only the built web client (`vite preview`) with the shared mock API (`mockApi`), no stack.
// Run: npx --prefix tests/e2e playwright test -c tests/e2e/visual.config.ts
const PORT = Number(process.env.KC_VISUAL_PORT ?? 5195);
process.env.KC_BASE_URL = `http://localhost:${PORT}`; // read by web-api.ts in the workers
export default defineConfig({
  testDir: ".",
  testMatch: /\.visual\.spec\.ts$/,
  workers: 1,
  snapshotPathTemplate: "{testDir}/__screenshots__/{testFilePath}/{arg}-{projectName}{ext}",
  // 0.05% of the pixels: 1% let a whole changed page pass (most of a page is empty background)
  expect: { toHaveScreenshot: { maxDiffPixelRatio: 0.0005, animations: "disabled" } },
  webServer: {
    // the build, not the dev server: Vite's inline refresh script is blocked by the site's CSP (web-api.ts)
    command: `npm run build --prefix ../../server/web && npm exec --prefix ../../server/web -- vite preview ../../server/web --port ${PORT} --strictPort`,
    url: `http://localhost:${PORT}/`,
    reuseExistingServer: false, // another project may answer on the port,
  },
  use: { baseURL: `http://localhost:${PORT}` },
  projects: [
    { name: "light", use: { colorScheme: "light" } },
    { name: "dark", use: { colorScheme: "dark" } },
  ],
});
