import { defineConfig } from "@playwright/test";
import { FAST } from "./speed";

// Stack L3 of the KeyConnect plugin inside the real LiteLLM admin site (plugin.spec.ts). Serial and on its own: it
// resets the install to "no group" first (setup in a few clicks), so run it before (or apart from) the other suites.
export default defineConfig({
  testDir: ".",
  testMatch: /plugin\.spec\.ts$/,
  workers: 1,
  use: { baseURL: process.env.KC_BASE_URL ?? `http://localhost:${process.env.KEYCONNECT_HTTP_PORT ?? 8480}`, viewport: { width: 1440, height: 900 }, ...FAST },
});
