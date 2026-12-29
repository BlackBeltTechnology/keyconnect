import type { Project } from "@playwright/test";

// Shared by every Playwright config. On your machine: no trace recording (it took a third of the time; add
// `--trace on` to look into a failure), a stuck click fails after 15 s instead of the whole test timeout, 7 of 10 cores.
// CI (or KC_E2E_ALL=1) records traces of failures and runs every screen size and theme.
const FULL = !!(process.env.CI || process.env.KC_E2E_ALL);
export const FAST = { trace: FULL ? "retain-on-failure" : "off", actionTimeout: 15_000, navigationTimeout: 30_000 } as const;
export const WORKERS = FULL ? undefined : "70%";
/** The named projects on your machine: each screen size once, both themes covered; all of them with CI or KC_E2E_ALL=1. */
export const local = <T extends Project>(all: T[], ...names: string[]): T[] => (FULL || process.argv.some((a) => a.startsWith("--project")) || process.env.TEST_WORKER_INDEX ? all : all.filter((p) => names.includes(p.name!)));
