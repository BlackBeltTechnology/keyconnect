// /v1/models -> pi models, the refresh (design D3, D4) and the dialect map (design D2).
import { KEY_REFUSED, NO_KEY, normaliseServer, resolveServer } from "./settings.ts";
import { state } from "./state.ts";

export type Dialect = "responses" | "chat_completions";

/** A pi model as the package lists it; extra fields (`recommendedApi`, `family`) survive pi's persistence. */
export type KeyConnectModel = {
  id: string;
  name: string;
  api: "keyconnect";
  provider: "keyconnect";
  baseUrl: string;
  reasoning: boolean;
  input: ("text" | "image")[];
  cost: { input: number; output: number; cacheRead: number; cacheWrite: number };
  contextWindow: number;
  maxTokens: number;
  recommendedApi: Dialect;
  family?: string;
  compat?: Record<string, unknown>;
};

const DEFAULT_CONTEXT = 128000;
const DEFAULT_OUTPUT = 16384;

// pi-ai picks chat completions compat from provider and URL, and sees only `keyconnect`. These are the settings
// its own detection gives the family's native provider (openai-completions.js `detectCompat`), applied per family.
const COMMON = { supportsStore: false, supportsDeveloperRole: false };
const FAMILY_COMPAT: Record<string, Record<string, unknown>> = {
  claude: { ...COMMON, thinkingFormat: "openai" },
  openai: { ...COMMON, thinkingFormat: "openai" },
  gemini: { ...COMMON, thinkingFormat: "openai" },
  deepseek: { ...COMMON, thinkingFormat: "deepseek", maxTokensField: "max_tokens", requiresReasoningContentOnAssistantMessages: true },
  kimi: { ...COMMON, thinkingFormat: "openai", supportsReasoningEffort: false, maxTokensField: "max_tokens" },
  glm: { ...COMMON, thinkingFormat: "zai", supportsReasoningEffort: false, maxTokensField: "max_tokens" },
};

/** pi compat settings of a conformance family over chat completions; a generic set for an unknown one. */
export function compatFor(family: string | undefined): Record<string, unknown> {
  return { ...((family && FAMILY_COMPAT[family]) || { ...COMMON, thinkingFormat: "openai" }) };
}

const price = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : 0);
const limit = (v: unknown, fallback: number): number => (typeof v === "number" && Number.isInteger(v) && v > 0 ? v : fallback);
const dialect = (v: unknown): Dialect => (v === "chat_completions" ? "chat_completions" : "responses");
const dialectKey = (server: string, id: string) => `${server}\n${id}`;

/** One `/v1/models` entry as a pi model of the server. */
export function mapModel(entry: any, server: string): KeyConnectModel {
  const types: unknown[] = Array.isArray(entry.input_types) ? entry.input_types : [];
  const input = (["text", "image"] as const).filter((t) => types.includes(t));
  const recommendedApi = dialect(entry.recommended_api);
  const family = typeof entry.family === "string" && entry.family ? entry.family : undefined;
  return {
    id: entry.id,
    name: entry.id,
    api: "keyconnect",
    provider: "keyconnect",
    baseUrl: `${server}/v1`,
    reasoning: entry.reasoning === true,
    input: input.length ? [...input] : ["text"],
    cost: {
      input: price(entry.input_cost_per_mtok),
      output: price(entry.output_cost_per_mtok),
      cacheRead: price(entry.cache_read_cost_per_mtok),
      cacheWrite: price(entry.cache_write_cost_per_mtok),
    },
    contextWindow: limit(entry.context_window, DEFAULT_CONTEXT),
    maxTokens: limit(entry.max_output_tokens, DEFAULT_OUTPUT),
    recommendedApi,
    ...(family ? { family } : {}),
    ...(recommendedApi === "chat_completions" ? { compat: compatFor(family) } : {}),
  };
}

/** The API for a model: the map of the server, else the model's own field, else `responses` (design D2). */
export function dialectOf(server: string, id: string, field: unknown): Dialect {
  return state().dialects.get(dialectKey(server, id)) ?? dialect(field);
}

function remember(server: string, models: readonly { id: string; recommendedApi?: unknown }[]): void {
  const { dialects } = state();
  for (const m of models) dialects.set(dialectKey(server, m.id), dialect(m.recommendedApi));
}

/** Models of a persisted or in-process list that belong to `server` (their endpoint equals `<server>/v1`). */
function ofServer(models: readonly any[] | undefined, server: string): any[] {
  return (models ?? []).filter((m) => m && typeof m.id === "string" && m.baseUrl === `${server}/v1`);
}

/** The server of a refresh: the stored sign-in's address, else `KEYCONNECT_BASE_URL`. Throws the no-server text. */
export function serverOf(credential: { server?: unknown } | undefined): string {
  return typeof credential?.server === "string" && credential.server ? normaliseServer(credential.server) : resolveServer();
}

/** The bare key of a refresh: the sign-in's `access`, else the key pi resolved (`$KEYCONNECT_API_KEY` or a generic API key). */
export function keyOf(credential: { access?: unknown; key?: unknown } | undefined): string {
  const key = [credential?.access, credential?.key].find((k) => typeof k === "string" && k);
  if (typeof key !== "string") throw new Error(NO_KEY);
  return key;
}

/** The offline phase: never throws. Persisted list, else the in-process one, else none; only the server's own. */
export function offlineModels(ctx: { stored?: { models?: readonly any[] }; credential?: { server?: unknown } }): any[] {
  let server: string;
  try {
    server = serverOf(ctx.credential);
  } catch {
    return [];
  }
  const persisted = ofServer(ctx.stored?.models, server);
  if (persisted.length) {
    remember(server, persisted);
    return persisted;
  }
  const list = state().list;
  return list && list.server === server ? ofServer(list.models, server) : [];
}

function failed(prefix: string, e: unknown): Error {
  return e instanceof Error ? e : new Error(`${prefix}: ${String(e)}`);
}

/** `GET <server>/v1/models` with the bare key. Throws only for a network failure; the caller classifies the answer. */
export async function getModelList(server: string, key: string, signal: AbortSignal): Promise<{ status: number; data?: any[] }> {
  signal.throwIfAborted();
  const res = await fetch(`${server}/v1/models`, {
    headers: { authorization: `Bearer ${key}`, accept: "application/json" },
    signal,
    redirect: "error",
  });
  if (res.status !== 200) return { status: res.status };
  try {
    const body: any = await res.json();
    return { status: 200, data: Array.isArray(body?.data) ? body.data : undefined };
  } catch {
    return { status: 200 };
  }
}

/** Network phase: fetch `/v1/models` with the resolved key, publish it for persistence, return the mapped list. */
export async function fetchModels(
  ctx: { credential?: { server?: unknown; access?: unknown; key?: unknown }; signal: AbortSignal; publish(p: { persist: unknown }): Promise<boolean> },
): Promise<KeyConnectModel[]> {
  const server = serverOf(ctx.credential);
  const key = keyOf(ctx.credential);
  let answer: { status: number; data?: any[] };
  try {
    answer = await getModelList(server, key, ctx.signal);
  } catch (e) {
    if (ctx.signal.aborted) throw failed("aborted", e);
    throw new Error(`KeyConnect: cannot reach ${server} (${e instanceof Error ? (e.cause as Error | undefined)?.message ?? e.message : "network error"}).`);
  }
  if (answer.status === 401) throw new Error(KEY_REFUSED);
  if (answer.status !== 200) throw new Error(`KeyConnect: the model list request failed with HTTP ${answer.status}.`);
  if (!answer.data) throw new Error("KeyConnect: unexpected model list; is this a KeyConnect server?");
  const models = answer.data.filter((e: any) => e && typeof e.id === "string" && e.id).map((e: any) => mapModel(e, server));
  state().list = { server, models };
  remember(server, models);
  await ctx.publish({ persist: { models, checkedAt: Date.now() } });
  return models;
}
