import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

export const STATE_KEY = Symbol.for("keyconnect.pi-provider");
const VARS = ["KEYCONNECT_API_KEY", "KEYCONNECT_BASE_URL", "KEYCONNECT_DEBUG"];

/** Run `fn` with the package's variables set to `patch` (others unset), a fresh temp dir and fresh package state. */
export async function withEnv<T>(patch: Record<string, string | undefined>, fn: (dir: string) => Promise<T> | T): Promise<T> {
  const saved: Record<string, string | undefined> = {};
  for (const v of VARS) { saved[v] = process.env[v]; delete process.env[v]; }
  const dir = mkdtempSync(join(tmpdir(), "kc-pi-"));
  for (const [k, v] of Object.entries(patch)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
  delete (globalThis as any)[STATE_KEY];
  try {
    return await fn(dir);
  } finally {
    for (const v of VARS) { if (saved[v] === undefined) delete process.env[v]; else process.env[v] = saved[v]; }
    delete (globalThis as any)[STATE_KEY];
    rmSync(dir, { recursive: true, force: true });
  }
}
