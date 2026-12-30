import { defineConfig } from "@playwright/test";
import { FAST } from "./speed";

// Tests that change state of the whole stack (they clear every admin or move the test clock, which ends other tests'
// sessions): never in parallel with others, they run on their own in stack-state.config.ts.
export const STACK_STATE = /@stack-state|membership\.spec\.ts/;

// L3 runs against the dev stack + test overlay (see tests/integration/conftest.py for how to start it).
export default defineConfig({
  testDir: ".",
  testIgnore: [/\.visual\.spec\.ts$/, /admin-mock\.spec\.ts$/, /desktop-relogin-mock\.spec\.ts$/, /plugin(-built)?\.spec\.ts$/, /every-page\.spec\.ts$/], // visual / admin-mock / plugin-built configs (no stack); plugin-stack.config.ts
  grepInvert: STACK_STATE,
  globalSetup: "./global-setup.ts",
  use: { baseURL: process.env.KC_BASE_URL ?? `http://localhost:${process.env.KEYCONNECT_HTTP_PORT ?? 8480}`, ...FAST },
  projects: [
    { name: "light", use: { colorScheme: "light" } },
    { name: "dark", use: { colorScheme: "dark" } },
    { name: "contrast", use: { colorScheme: "dark", contrast: "more" } },
  ],
});
