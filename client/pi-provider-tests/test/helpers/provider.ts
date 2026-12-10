import factory from "../../../pi-provider/src/index.ts";

export type Registered = { name: string; config: any };

/** Run the factory against a recording pi and return what it registered. */
export function register(): Registered[] {
  const calls: Registered[] = [];
  (factory as any)({ registerProvider: (name: string, config: any) => calls.push({ name, config }) });
  return calls;
}

export function provider(): any {
  return register()[0].config;
}

export type Published = { persist?: any; update?: () => void };

/** A refresh context like pi-ai's `RefreshModelsContext`. */
export function refreshCtx(over: Record<string, unknown> = {}) {
  const published: Published[] = [];
  const ctx = {
    allowNetwork: true,
    credential: undefined as any,
    stored: undefined as any,
    signal: new AbortController().signal,
    baseUrl: undefined,
    publish: async (p: Published) => { published.push(p); return true; },
    ...over,
  };
  return { ctx, published };
}

export const wireModels = (await import("node:fs")).readFileSync(new URL("../fixtures/models.json", import.meta.url), "utf8");

export const USAGE_ZERO = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, totalTokens: 0, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } };

/** Refresh against `serverUrl` (env must point at it) and return the mapped models by id. */
export async function listed(serverUrl: string, key = "kc-stored"): Promise<Record<string, any>> {
  process.env.KEYCONNECT_BASE_URL = serverUrl;
  const models = await provider().refreshModels(refreshCtx({ credential: { type: "api_key", key } }).ctx);
  return Object.fromEntries(models.map((m: any) => [m.id, m]));
}

export const userContext = (text = "hi") => ({ messages: [{ role: "user", content: text, timestamp: Date.now() }] }) as any;

/** Drain a stream; return its events and result. */
export async function drain(stream: any): Promise<{ events: any[]; result: any }> {
  const events: any[] = [];
  for await (const e of stream) events.push(e);
  return { events, result: await stream.result() };
}

export const terminals = (events: any[]) => events.filter((e) => e.type === "done" || e.type === "error");
