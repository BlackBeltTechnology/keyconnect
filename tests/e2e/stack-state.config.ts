import { defineConfig } from "@playwright/test";
import base, { STACK_STATE } from "./playwright.config";

// The stack L3 tests that change state of the whole stack (admin seats, test clock, first admin), one at a time and
// apart from the parallel run of playwright.config.ts. Same stack, run after it:
//   npx --prefix tests/e2e playwright test -c tests/e2e/stack-state.config.ts
export default defineConfig({ ...base, grep: STACK_STATE, grepInvert: undefined, workers: 1, projects: [{ name: "light", use: { colorScheme: "light" } }] });
