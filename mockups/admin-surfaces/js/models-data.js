// Models page fixtures (design D28): the served map as LiteLLM sees it (KeyConnect's cost map, models.dev prices), 120
// model ids from 6 makers with dated snapshots, the routes (provider definitions) that serve them and the admin's
// connection settings. Prices per 1M tokens; caps letters: v vision, t tools, r reasoning, c prompt caching, p PDF input.
import { ACCOUNTS, PROVIDERS } from "./data.js";

export const MAKERS = {
  anthropic: "Anthropic", openai: "OpenAI", gemini: "Google", mistral: "Mistral", deepseek: "DeepSeek", glm: "Z.ai",
};

// [id without the maker prefix, context, max output, in, out, cache read, caps]
const RAW = {
  anthropic: [
    ["claude-opus-4-5", 200000, 64000, 5, 25, 0.5, "vtrcp"], ["claude-opus-4-5-20251101", 200000, 64000, 5, 25, 0.5, "vtrcp"],
    ["claude-opus-4-1", 200000, 32000, 15, 75, 1.5, "vtrcp"], ["claude-opus-4-1-20250805", 200000, 32000, 15, 75, 1.5, "vtrcp"],
    ["claude-opus-4", 200000, 32000, 15, 75, 1.5, "vtrcp"], ["claude-opus-4-20250514", 200000, 32000, 15, 75, 1.5, "vtrcp"],
    ["claude-sonnet-4-5", 200000, 64000, 3, 15, 0.3, "vtrcp"], ["claude-sonnet-4-5-20250929", 200000, 64000, 3, 15, 0.3, "vtrcp"],
    ["claude-sonnet-4", 200000, 64000, 3, 15, 0.3, "vtrcp"], ["claude-sonnet-4-20250514", 200000, 64000, 3, 15, 0.3, "vtrcp"],
    ["claude-haiku-4-5", 200000, 64000, 1, 5, 0.1, "vtrcp"], ["claude-haiku-4-5-20251001", 200000, 64000, 1, 5, 0.1, "vtrcp"],
    ["claude-3-7-sonnet", 200000, 64000, 3, 15, 0.3, "vtrcp"], ["claude-3-7-sonnet-20250219", 200000, 64000, 3, 15, 0.3, "vtrcp"],
    ["claude-3-5-sonnet", 200000, 8192, 3, 15, 0.3, "vtcp"], ["claude-3-5-sonnet-20241022", 200000, 8192, 3, 15, 0.3, "vtcp"],
    ["claude-3-5-sonnet-20240620", 200000, 8192, 3, 15, 0.3, "vtcp"],
    ["claude-3-5-haiku", 200000, 8192, 0.8, 4, 0.08, "vtc"], ["claude-3-5-haiku-20241022", 200000, 8192, 0.8, 4, 0.08, "vtc"],
    ["claude-3-opus", 200000, 4096, 15, 75, 1.5, "vtc"], ["claude-3-opus-20240229", 200000, 4096, 15, 75, 1.5, "vtc"],
  ],
  openai: [
    ["gpt-5.1", 400000, 128000, 1.25, 10, 0.125, "vtrcp"], ["gpt-5.1-codex", 400000, 128000, 1.25, 10, 0.125, "vtrc"],
    ["gpt-5.1-codex-mini", 400000, 128000, 0.25, 2, 0.025, "vtrc"],
    ["gpt-5", 400000, 128000, 1.25, 10, 0.125, "vtrcp"], ["gpt-5-2025-08-07", 400000, 128000, 1.25, 10, 0.125, "vtrcp"],
    ["gpt-5-mini", 400000, 128000, 0.25, 2, 0.025, "vtrcp"], ["gpt-5-mini-2025-08-07", 400000, 128000, 0.25, 2, 0.025, "vtrcp"],
    ["gpt-5-nano", 400000, 128000, 0.05, 0.4, 0.005, "vtrcp"], ["gpt-5-nano-2025-08-07", 400000, 128000, 0.05, 0.4, 0.005, "vtrcp"],
    ["gpt-5-codex", 400000, 128000, 1.25, 10, 0.125, "vtrc"], ["gpt-5-pro", 400000, 272000, 15, 120, null, "vtrp"],
    ["gpt-4.1", 1047576, 32768, 2, 8, 0.5, "vtcp"], ["gpt-4.1-2025-04-14", 1047576, 32768, 2, 8, 0.5, "vtcp"],
    ["gpt-4.1-mini", 1047576, 32768, 0.4, 1.6, 0.1, "vtcp"], ["gpt-4.1-mini-2025-04-14", 1047576, 32768, 0.4, 1.6, 0.1, "vtcp"],
    ["gpt-4.1-nano", 1047576, 32768, 0.1, 0.4, 0.025, "vtcp"],
    ["gpt-4o", 128000, 16384, 2.5, 10, 1.25, "vtcp"], ["gpt-4o-2024-11-20", 128000, 16384, 2.5, 10, 1.25, "vtcp"],
    ["gpt-4o-2024-08-06", 128000, 16384, 2.5, 10, 1.25, "vtcp"],
    ["gpt-4o-mini", 128000, 16384, 0.15, 0.6, 0.075, "vtcp"], ["gpt-4o-mini-2024-07-18", 128000, 16384, 0.15, 0.6, 0.075, "vtcp"],
    ["gpt-4o-search-preview", 128000, 16384, 2.5, 10, null, ""], ["gpt-4o-mini-search-preview", 128000, 16384, 0.15, 0.6, null, ""],
    ["chatgpt-4o-latest", 128000, 16384, 5, 15, null, "v"],
    ["gpt-4-turbo", 128000, 4096, 10, 30, null, "vt"], ["gpt-4-turbo-2024-04-09", 128000, 4096, 10, 30, null, "vt"],
    ["gpt-4", 8192, 4096, 30, 60, null, "t"], ["gpt-3.5-turbo", 16385, 4096, 0.5, 1.5, null, "t"], ["gpt-3.5-turbo-0125", 16385, 4096, 0.5, 1.5, null, "t"],
    ["o3", 200000, 100000, 2, 8, 0.5, "vtrcp"], ["o3-2025-04-16", 200000, 100000, 2, 8, 0.5, "vtrcp"],
    ["o3-pro", 200000, 100000, 20, 80, null, "vtrp"], ["o3-mini", 200000, 100000, 1.1, 4.4, 0.55, "trc"],
    ["o3-deep-research", 200000, 100000, 10, 40, 2.5, "vrc"],
    ["o4-mini", 200000, 100000, 1.1, 4.4, 0.275, "vtrcp"], ["o4-mini-2025-04-16", 200000, 100000, 1.1, 4.4, 0.275, "vtrcp"],
    ["o4-mini-deep-research", 200000, 100000, 2, 8, 0.5, "vrc"],
    ["o1", 200000, 100000, 15, 60, 7.5, "vtrcp"], ["o1-2024-12-17", 200000, 100000, 15, 60, 7.5, "vtrcp"], ["o1-pro", 200000, 100000, 150, 600, null, "vtrp"],
    ["codex-mini-latest", 200000, 100000, 1.5, 6, 0.375, "vtrc"],
  ],
  gemini: [
    ["gemini-3-pro-preview", 1048576, 65536, 2, 12, 0.2, "vtrcp"],
    ["gemini-2.5-pro", 1048576, 65536, 1.25, 10, 0.31, "vtrcp"], ["gemini-2.5-flash", 1048576, 65536, 0.3, 2.5, 0.075, "vtrcp"],
    ["gemini-2.5-flash-preview-09-2025", 1048576, 65536, 0.3, 2.5, 0.075, "vtrcp"],
    ["gemini-2.5-flash-lite", 1048576, 65536, 0.1, 0.4, 0.025, "vtrcp"], ["gemini-2.5-flash-lite-preview-09-2025", 1048576, 65536, 0.1, 0.4, 0.025, "vtrcp"],
    ["gemini-2.5-computer-use-preview-10-2025", 128000, 64000, 1.25, 10, null, "vtr"],
    ["gemini-flash-latest", 1048576, 65536, 0.3, 2.5, 0.075, "vtrcp"], ["gemini-flash-lite-latest", 1048576, 65536, 0.1, 0.4, 0.025, "vtrcp"],
    ["gemini-2.0-flash", 1048576, 8192, 0.1, 0.4, 0.025, "vtcp"], ["gemini-2.0-flash-001", 1048576, 8192, 0.1, 0.4, 0.025, "vtcp"],
    ["gemini-2.0-flash-lite", 1048576, 8192, 0.075, 0.3, null, "vtp"], ["gemini-2.0-flash-lite-001", 1048576, 8192, 0.075, 0.3, null, "vtp"],
    ["gemini-1.5-pro", 2097152, 8192, 1.25, 5, 0.3125, "vtcp"], ["gemini-1.5-pro-002", 2097152, 8192, 1.25, 5, 0.3125, "vtcp"],
    ["gemini-1.5-flash", 1048576, 8192, 0.075, 0.3, 0.01875, "vtcp"], ["gemini-1.5-flash-002", 1048576, 8192, 0.075, 0.3, 0.01875, "vtcp"],
    ["gemini-1.5-flash-8b", 1048576, 8192, 0.0375, 0.15, 0.01, "vtcp"],
    ["gemma-3-27b-it", 131072, 8192, 0, 0, null, "v"], ["gemma-3-12b-it", 131072, 8192, 0, 0, null, "v"], ["gemma-3-4b-it", 131072, 8192, 0, 0, null, "v"],
    ["gemini-robotics-er-1.5-preview", 1048576, 65536, 0.3, 2.5, null, "vtr"],
  ],
  mistral: [
    ["mistral-large-latest", 131072, 131072, 2, 6, null, "vt"], ["mistral-large-2411", 131072, 131072, 2, 6, null, "t"],
    ["mistral-medium-latest", 131072, 131072, 0.4, 2, null, "vt"], ["mistral-medium-2508", 131072, 131072, 0.4, 2, null, "vt"],
    ["mistral-small-latest", 131072, 131072, 0.1, 0.3, null, "vt"], ["mistral-small-2506", 131072, 131072, 0.1, 0.3, null, "vt"],
    ["codestral-latest", 256000, 256000, 0.3, 0.9, null, "t"], ["codestral-2508", 256000, 256000, 0.3, 0.9, null, "t"],
    ["devstral-medium-2507", 131072, 131072, 0.4, 2, null, "t"], ["devstral-small-2507", 131072, 131072, 0.1, 0.3, null, "t"],
    ["devstral-small-latest", 131072, 131072, 0.1, 0.3, null, "t"],
    ["magistral-medium-latest", 40000, 40000, 2, 5, null, "tr"], ["magistral-medium-2509", 128000, 40000, 2, 5, null, "vtr"],
    ["magistral-small-latest", 40000, 40000, 0.5, 1.5, null, "tr"], ["magistral-small-2509", 128000, 40000, 0.5, 1.5, null, "vtr"],
    ["ministral-8b-latest", 131072, 131072, 0.1, 0.1, null, "t"], ["ministral-3b-latest", 131072, 131072, 0.04, 0.04, null, "t"],
    ["pixtral-large-latest", 131072, 131072, 2, 6, null, "vt"], ["pixtral-12b-2409", 131072, 131072, 0.15, 0.15, null, "vt"],
    ["open-mistral-nemo", 131072, 131072, 0.15, 0.15, null, "t"], ["mistral-saba-latest", 32768, 32768, 0.2, 0.6, null, ""],
    ["voxtral-small-latest", 32768, 32768, 0.1, 0.3, null, "t"], ["voxtral-mini-latest", 32768, 32768, 0.04, 0.04, null, ""],
  ],
  deepseek: [
    ["deepseek-chat", 131072, 8192, 0.27, 1.1, 0.07, "tc"], ["deepseek-reasoner", 131072, 65536, 0.55, 2.19, 0.14, "rc"],
    ["deepseek-coder", 131072, 8192, 0.27, 1.1, 0.07, "tc"],
  ],
  glm: [
    ["glm-4.6", 200000, 128000, 0.6, 2.2, 0.11, "trc"], ["glm-4.5", 131072, 98304, 0.6, 2.2, 0.11, "trc"],
    ["glm-4.5-air", 131072, 98304, 0.2, 1.1, 0.03, "trc"], ["glm-4.5-airx", 131072, 98304, 1.1, 4.5, 0.22, "trc"],
    ["glm-4.5-x", 131072, 98304, 2.2, 8.9, 0.45, "trc"], ["glm-4.5-flash", 131072, 98304, 0, 0, null, "tr"],
    ["glm-4.5v", 65536, 16384, 0.6, 1.8, 0.11, "vtr"], ["glm-4-32b-0414-128k", 131072, 16384, 0.1, 0.1, null, "t"],
    ["glm-4-plus", 131072, 4096, 0.7, 0.7, null, "t"], ["glm-4-flash", 131072, 4096, 0, 0, null, "t"],
  ],
};

// Routes = provider definitions: the account kind a request goes out through. Subscription sign-ins carry no added
// headers (gateway-runtime "Claude requests carry no added client identity").
export const ROUTES = {
  anthropic: { name: "Claude", kind: "subscription", host: "api.anthropic.com", litellm: "anthropic/*" },
  copilot: { name: "GitHub Copilot", kind: "subscription", host: "api.githubcopilot.com", litellm: "openai/*", own: ["Copilot-Integration-Id", "Editor-Version", "Editor-Plugin-Version", "Openai-Intent", "X-Github-Api-Version"] },
  chatgpt: { name: "ChatGPT", kind: "subscription", host: "chatgpt.com", litellm: "chatgpt/*" },
  openai: { name: "OpenAI API", kind: "api", host: "api.openai.com", litellm: "openai/*" },
  gemini: { name: "Gemini", kind: "subscription", host: "cloudcode-pa.googleapis.com", litellm: "kc_gemini_code_assist/*" },
  mistral: { name: "Mistral API", kind: "api", host: "api.mistral.ai", litellm: "mistral/*" },
  deepseek: { name: "DeepSeek", kind: "api", host: "api.deepseek.com", litellm: "deepseek/*" },
  glm: { name: "Z.ai GLM Coding Plan", kind: "subscription", host: "api.z.ai", litellm: "anthropic/*" },
};

const COPILOT = ["anthropic/claude-sonnet-4-5", "anthropic/claude-sonnet-4", "anthropic/claude-haiku-4-5", "anthropic/claude-opus-4-1",
  "openai/gpt-5", "openai/gpt-5-mini", "openai/gpt-5.1", "openai/gpt-5-codex", "openai/gpt-4.1", "openai/gpt-4o", "gemini/gemini-2.5-pro"];
const CHATGPT = /^openai\/(gpt-5|codex)/;

const DATED = /^(.*)-(\d{8}|\d{4}-\d{2}-\d{2})$/;

/** Every served model id with LiteLLM's data; `base` = the alias a dated snapshot folds under. */
export const MODELS_ALL = Object.entries(RAW).flatMap(([maker, rows]) => rows.map(([name, ctx, out, pin, pout, cache, caps]) => ({
  id: `${maker}/${name}`, name, maker, ctx, out, price: { in: pin, out: pout, cache }, caps,
})));
const ids = new Set(MODELS_ALL.map((m) => m.id));
for (const m of MODELS_ALL) { const d = m.id.match(DATED); if (d && ids.has(d[1])) m.base = d[1]; }

// Accounts serve their family's models (Copilot and ChatGPT a subset), so groups and routes follow the accounts.
const serves = (a, id) => {
  if (a.provider === "copilot") return COPILOT.includes(id) || COPILOT.includes(id.match(DATED)?.[1]);
  if (a.provider === "chatgpt") return CHATGPT.test(id);
  if (a.provider === "anthropic") return id.startsWith("anthropic/");
  return id.startsWith(`${a.provider}/`);
};
PROVIDERS.mistral = { name: "Mistral API", short: "Mi" };
ACCOUNTS.push({
  id: "a-tomas-mistral", name: "Mistral key", provider: "mistral", plan: "metered", tier: "$40 per week",
  owner: "u-tomas", group: "data", status: "active", sharing: true, limit: 50, leftovers: false,
  capacity: null, pins: 0, inflight: 0, budget: 40, spent7d: 6.1, price: { in: 2, out: 6 }, models: [], windows: [], gifts: [],
});
for (const a of ACCOUNTS) a.models = MODELS_ALL.filter((m) => serves(a, m.id)).map((m) => m.id);

/** Gateway values in git (`ops/litellm/config.yaml` router_settings), read-only. */
export const GATEWAY = { timeout: 600, streamTimeout: 120 };
/** Admin connection settings (KeyConnect-owned). Header values are never sent to the page: name + "set" only. */
export const MODEL_SETTINGS = { "openai/o3-pro": { streamTimeout: 300 } };
export const ROUTE_SETTINGS = { deepseek: { timeout: 300, streamTimeout: 60, headers: [{ name: "X-Egress-Token" }] } };

export const COST_MAP = { version: "16 Dec 09:00", source: "models.dev", models: 214 };
export const ALIASES = [
  { alias: "claude", target: "anthropic/claude-sonnet-4-5" },
  { alias: "gpt", target: "openai/gpt-5" },
  { alias: "flash", target: "gemini/gemini-2.5-flash" },
];

// Header names an admin may never add (design D28), lower case; prefixes end with "*".
export const HEADER_NEVER = {
  key: ["authorization", "proxy-authorization", "x-api-key", "api-key", "x-goog-api-key", "cookie", "chatgpt-account-id", "openai-organization", "openai-project"],
  ours: ["user-agent", "x-app", "anthropic-beta", "anthropic-version", "host", "content-length", "content-type", "transfer-encoding", "connection", "te", "upgrade",
    "keep-alive", "accept-encoding", "forwarded", "x-forwarded-*", "x-kc-*", "x-keyconnect-*", "x-litellm-*", "litellm-*"],
};
