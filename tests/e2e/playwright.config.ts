import { defineConfig } from "@playwright/test";

// L3 runs against the dev stack + test overlay (see tests/integration/conftest.py for how to start it).
export default defineConfig({
  testDir: ".",
  testIgnore: [/\.visual\.spec\.ts$/, /admin-mock\.spec\.ts$/], // visual.config.ts / admin-mock.config.ts (no stack)
  globalSetup: "./global-setup.ts",
  use: { baseURL: process.env.KC_BASE_URL ?? "http://localhost:8480", trace: "retain-on-failure" },
  projects: [
    { name: "light", use: { colorScheme: "light" } },
    { name: "dark", use: { colorScheme: "dark" } },
    { name: "contrast", use: { colorScheme: "dark", contrast: "more" } },
  ],
});
