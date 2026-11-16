// Mock fixtures for the mockup. Model metadata is a REAL models.dev snapshot; everything
// else (people, accounts, usage, benchmark scores) is invented and labelled as mock in the UI.
import { MODELS_SNAPSHOT } from "./models-snapshot.js";

let s = 7;
const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647);
const now = Math.floor(Date.UTC(2026, 10, 16, 13, 40) / 1000);

export const series = (points, stepSec, base, noise, trend = 0, daily = 0) =>
  Array.from({ length: points }, (_, i) => {
    const hour = ((now - (points - i) * stepSec) / 3600) % 24;
    const wave = daily ? Math.max(0, Math.sin(((hour - 7) / 24) * Math.PI * 2)) * daily : 0;
    return Math.max(0, +(base + wave + trend * i + (rnd() - 0.5) * noise).toFixed(3));
  });
export const timeAxis = (points, stepSec) => Array.from({ length: points }, (_, i) => now - (points - i) * stepSec);

export const me = { id: "u1", name: "Ben Miller", email: "ben.miller@northwind-labs.dev", group: "platform", role: "admin" };

export const users = [
  me,
  { id: "u2", name: "Priya Raman", email: "priya.raman@northwind-labs.dev", group: "platform", role: "member", spend7d: 182.4, limit: "$300 / week" },
  { id: "u3", name: "Tomás Herrera", email: "tomas.herrera@northwind-labs.dev", group: "platform", role: "member", spend7d: 96.1, limit: "Default" },
  { id: "u4", name: "Lena Vogt", email: "lena.vogt@northwind-labs.dev", group: "data-science", role: "member", spend7d: 241.7, limit: "$400 / week" },
  { id: "u5", name: "Kenji Watanabe", email: "kenji.watanabe@northwind-labs.dev", group: "platform", role: "member", spend7d: 12.3, limit: "Default" },
  { id: "u6", name: "Marta Kowalska", email: "marta.kowalska@northwind-labs.dev", group: "design", role: "member", spend7d: 33.8, limit: "Default" },
  { id: "u7", name: "Daniel Okafor", email: "daniel.okafor@northwind-labs.dev", group: "data-science", role: "member", spend7d: 140.2, limit: "Default" },
  { id: "u8", name: "Sofia Lindqvist", email: "sofia.lindqvist@northwind-labs.dev", group: "design", role: "member", spend7d: 8.9, limit: "Default" },
];
users[0].spend7d = 214.6; users[0].limit = "Admin";

// Groups are isolated tenants (from Keycloak): members see only their own group's people and accounts.
export const groups = [
  { id: "platform", name: "platform", members: 4, accounts: 6, spend7d: 505.4 },
  { id: "data-science", name: "data-science", members: 2, accounts: 2, spend7d: 381.9 },
  { id: "design", name: "design", members: 2, accounts: 2, spend7d: 42.7 },
];
export const groupOf = (userId) => users.find((u) => u.id === userId)?.group;


export const providers = {
  anthropic: { id: "anthropic", name: "Anthropic", short: "An", oauth: true },
  "openai-codex": { id: "openai-codex", name: "ChatGPT (Codex)", short: "Cx", oauth: true },
  "github-copilot": { id: "github-copilot", name: "GitHub Copilot", short: "GH", oauth: true },
  "gemini-cli": { id: "gemini-cli", name: "Gemini CLI", short: "Gm", oauth: true },
  antigravity: { id: "antigravity", name: "Antigravity", short: "Ag", oauth: true },
  kiro: { id: "kiro", name: "Kiro", short: "Ki", oauth: true },
  qwen: { id: "qwen", name: "Qwen Code", short: "Qw", oauth: true },
  kimi: { id: "kimi", name: "Kimi Coding", short: "Km", oauth: true },
  zai: { id: "zai", name: "Z.ai GLM Coding", short: "Z", oauth: false },
  openai: { id: "openai", name: "OpenAI API", short: "Oa", oauth: false },
  deepseek: { id: "deepseek", name: "DeepSeek API", short: "Ds", oauth: false },
  openrouter: { id: "openrouter", name: "OpenRouter", short: "OR", oauth: false },
};

const W = (label, used, resetMin, split) => ({ label, used, resetMin, split });
export const accounts = [
  { id: "a1", provider: "anthropic", label: "Claude Max 20x", identity: "ben.miller@northwind-labs.dev", owner: "u1", plan: "subscription_window", status: "active",
    windows: [W("5-hour window", 46, 132, { owner: 30, grant: 9, public: 7 }), W("Weekly", 62, 3 * 1440 + 310, { owner: 41, grant: 12, public: 9 })],
    share: { mode: "percent", public: 30, reserve: 40, guestConcurrency: 2, grants: [{ type: "user", subject: "u3", pct: 15 }, { type: "user", subject: "u2", pct: 10 }] },
    tokenExpiresMin: 312, lastRefreshMin: 38, monthlyFee: 200, valueMonth: 1412.6, models: 6 },
  { id: "a2", provider: "openai-codex", label: "ChatGPT Pro", identity: "priya.raman@northwind-labs.dev", owner: "u2", plan: "subscription_window", status: "active",
    windows: [W("5-hour window", 18, 41, { owner: 12, grant: 0, public: 6 }), W("Weekly", 71, 1440 + 95, { owner: 52, grant: 0, public: 19 })],
    share: { mode: "percent", public: 25, reserve: 50, guestConcurrency: 2, grants: [] }, tokenExpiresMin: 6120, lastRefreshMin: 220, monthlyFee: 200, valueMonth: 968.2, models: 5 },
  { id: "a3", provider: "github-copilot", label: "Copilot Business", identity: "therrera (GitHub)", owner: "u3", plan: "subscription_requests", status: "active",
    windows: [W("Premium requests (month)", 70.7, 14 * 1440 + 600, { owner: 51, grant: 8, public: 11.7 })], requests: { used: 212, total: 300 },
    share: { mode: "percent", public: 20, reserve: 60, guestConcurrency: 1, grants: [{ type: "user", subject: "u1", pct: 10 }] }, tokenExpiresMin: 22, lastRefreshMin: 3, monthlyFee: 19, valueMonth: 288.4, models: 6 },
  { id: "a4", provider: "gemini-cli", label: "Google AI Pro", identity: "lena.vogt@gmail.com", owner: "u4", plan: "subscription_window", status: "expiring",
    windows: [W("Daily requests", 33, 620, { owner: 33, grant: 0, public: 0 })], share: { mode: "percent", public: 0, reserve: 100, guestConcurrency: 0, grants: [{ type: "user", subject: "u7", pct: 40 }] },
    tokenExpiresMin: 47, lastRefreshMin: 1440 * 5, monthlyFee: 20, valueMonth: 121.0, models: 4, warning: "Refresh token unused for 5 days. Keep-alive refresh scheduled in 12 minutes." },
  { id: "a5", provider: "anthropic", label: "Claude Pro", identity: "kenji.watanabe@northwind-labs.dev", owner: "u5", plan: "subscription_window", status: "needs_reauth",
    windows: [W("5-hour window", 0, 0, { owner: 0, grant: 0, public: 0 }), W("Weekly", 23, 4 * 1440, { owner: 23, grant: 0, public: 0 })],
    share: { mode: "percent", public: 15, reserve: 70, guestConcurrency: 1, grants: [] }, tokenExpiresMin: -95, lastRefreshMin: 1440 * 2, monthlyFee: 20, valueMonth: 64.3, models: 5,
    warning: "Refresh rejected by Anthropic (invalid_grant). Kenji was notified 1h 35m ago." },
  { id: "a6", provider: "openai", label: "OpenAI API (platform)", identity: "org-northwind / proj platform", owner: "u1", plan: "metered", status: "active",
    budget: { unit: "usd", period: "month", cap: 600, used: 287.3 }, share: { mode: "usd", public: 150, period: "week", reserve: 0, guestConcurrency: 4, grants: [{ type: "user", subject: "u5", usd: 100 }] },
    tokenExpiresMin: null, models: 6 },
  { id: "a7", provider: "kimi", label: "Kimi Coding Plan", identity: "marta.k (Moonshot)", owner: "u6", plan: "subscription_window", status: "active",
    windows: [W("5-hour window", 9, 220, { owner: 4, grant: 0, public: 5 }), W("Weekly", 27, 5 * 1440, { owner: 15, grant: 0, public: 12 })],
    share: { mode: "percent", public: 50, reserve: 30, guestConcurrency: 3, grants: [] }, tokenExpiresMin: 9000, lastRefreshMin: 600, monthlyFee: 19, valueMonth: 74.9, models: 4 },
  { id: "a8", provider: "deepseek", label: "DeepSeek API", identity: "daniel.okafor (DeepSeek)", owner: "u7", plan: "metered", status: "cooldown",
    budget: { unit: "tokens", period: "week", cap: 50e6, used: 31.4e6 }, share: { mode: "tokens", public: 20e6, period: "week", reserve: 0, guestConcurrency: 4, grants: [] },
    cooldown: { model: "deepseek-v4-pro", untilMin: 4, reason: "429 from provider, retry-after 240 s" }, models: 4 },
  { id: "a9", provider: "openrouter", label: "OpenRouter credits", identity: "sofia.l (OpenRouter)", owner: "u8", plan: "prepaid", status: "active",
    budget: { unit: "usd", period: "balance", cap: 200, used: 116.6 }, share: { mode: "usd", public: 40, period: "week", reserve: 0, guestConcurrency: 2, grants: [] }, models: 412 },
  { id: "a10", provider: "zai", label: "GLM Coding Plan", identity: "ben.miller (Z.ai)", owner: "u1", plan: "subscription_window", status: "active",
    windows: [W("5-hour window", 12, 260, { owner: 12, grant: 0, public: 0 })], share: { mode: "percent", public: 0, reserve: 100, guestConcurrency: 0, grants: [] },
    tokenExpiresMin: null, monthlyFee: 15, valueMonth: 58.1, models: 6 },
];

export const userById = (id) => users.find((u) => u.id === id);
export const accountById = (id) => accounts.find((a) => a.id === id);

// Real models.dev data + mock per-model usage and mock Artificial Analysis scores.
const AA = { "claude-fable-5-2": 71, "claude-opus-5-5": 68, "claude-sonnet-5-5": 64, "claude-haiku-5-5": 49, "gpt-6.1-sol": 69, "gpt-6.1-terra": 61, "gpt-6-luna": 46,
  "gpt-6-astra": 73, "gemini-4-hydrogen": 66, "gemini-4-carbon": 63, "gemini-3.8-flash": 52, "kimi-k3.1-pro": 60, "kimi-k2.7-code": 51, "glm-5.3": 57, "glm-5.3-flash": 44,
  "deepseek-v4-pro": 59, "deepseek-v4-flash": 50, "mistral-large-4": 48 };
const SPEED = { "claude-haiku-5-5": 212, "claude-sonnet-5-5": 96, "claude-opus-5-5": 58, "claude-fable-5-2": 44, "gpt-6-luna": 240, "gpt-6.1-terra": 132, "gpt-6.1-sol": 88, "gpt-6-astra": 41,
  "gemini-3.8-flash": 260, "gemini-4-hydrogen": 140, "gemini-4-carbon": 118, "kimi-k3.1-pro": 72, "kimi-k2.7-code": 110, "glm-5.3": 85, "glm-5.3-flash": 190, "deepseek-v4-pro": 64, "deepseek-v4-flash": 150, "mistral-large-4": 98 };
const providerOf = { anthropic: "anthropic", openai: "openai-codex", google: "gemini-cli", "github-copilot": "github-copilot", moonshotai: "kimi", zai: "zai", deepseek: "deepseek", mistral: "openrouter" };
const norm = (id) => id.replace(/\./g, "-");
for (const t of [AA, SPEED]) for (const k of Object.keys(t)) t[norm(k)] = t[k];
const seen = new Set();
export const models = MODELS_SNAPSHOT.filter((m) => {
  const key = m.id.replace(/\./g, "-");
  if (seen.has(key)) return false; seen.add(key); return true;
}).slice(0, 34).map((m, i) => ({
  ...m,
  key: m.id.replace(/\./g, "-"),
  via: providerOf[m.provider] || m.provider,
  aa: AA[m.id.replace(/\./g, "-")] ?? null,
  speed: SPEED[m.id.replace(/\./g, "-")] ?? null,
  ttft: SPEED[m.id.replace(/\./g, "-")] ? Math.round(300 + 40000 / SPEED[m.id.replace(/\./g, "-")]) : null,
  myRequests7d: [1840, 0, 6210, 912, 0, 120, 3020, 410, 0, 77, 2290, 0][i % 12],
  myLatencyP50: 900 + ((i * 397) % 2600),
  isNew: m.release >= "2026-11-01",
  source: i % 9 === 4 ? "openrouter" : "models.dev",
}));

export const keys = [
  { id: "k1", name: "pi on laptop", prefix: "kc_live_7Hq2", created: "2026-09-02", lastUsedMin: 3, scope: "All my models", status: "active", spend7d: 141.2 },
  { id: "k2", name: "Claude Code workstation", prefix: "kc_live_c91F", created: "2026-10-11", lastUsedMin: 52, scope: "anthropic/*", status: "active", spend7d: 66.9 },
  { id: "k3", name: "CI evaluation runner", prefix: "kc_live_Zp0d", created: "2026-08-20", lastUsedMin: 1440 * 3, scope: "gpt-6-luna, glm-5.3-flash", status: "active", spend7d: 6.5, cap: "$20 / week" },
  { id: "k4", name: "old desktop", prefix: "kc_live_Ab3x", created: "2026-04-14", lastUsedMin: 1440 * 41, scope: "All my models", status: "revoked", spend7d: 0 },
];

export const events = [
  { id: "e1", min: 4, kind: "cooldown", tone: "warn", icon: "clock", title: "DeepSeek API cooling down on deepseek-v4-pro", body: "Provider returned 429 with retry-after 240 s. Requests fail over to other accounts." },
  { id: "e2", min: 12, kind: "catalog", tone: "info", icon: "sparkles", title: "New model available: gemini-4-hydrogen", body: "Added from models.dev at 13:28. Usable through Google AI Pro and Copilot Business." },
  { id: "e3", min: 47, kind: "quota", tone: "warn", icon: "gauge", title: "ChatGPT Pro weekly window at 71%", body: "Your public share is 25%. Guests will be routed elsewhere after 75%." },
  { id: "e4", min: 95, kind: "reauth", tone: "danger", icon: "alert-triangle", title: "Claude Pro (Kenji Watanabe) needs re-login", body: "Refresh rejected with invalid_grant. Shared capacity from this account is paused." },
  { id: "e5", min: 180, kind: "refresh", tone: "ok", icon: "refresh", title: "Claude Max 20x token refreshed", body: "Keep-alive refresh succeeded. Next refresh in 4h 12m." },
  { id: "e6", min: 1440 + 30, kind: "key", tone: "info", icon: "key", title: "Key \"Claude Code workstation\" rotated", body: "The desktop app updated ~/.claude/settings.json automatically." },
  { id: "e7", min: 1440 * 2, kind: "update", tone: "ok", icon: "arrow-up-circle", title: "Gateway updated to LiteLLM 1.111.0", body: "All 1,284 conformance checks passed. Previous image kept for rollback." },
];

export const catalog = {
  sources: [
    { name: "models.dev", role: "Primary metadata", status: "healthy", lastMin: 12, next: "in 48m", models: 1873, changes: "+2 models, 1 price change" },
    { name: "OpenRouter", role: "Fallback metadata", status: "healthy", lastMin: 12, next: "in 48m", models: 468, changes: "no change" },
    { name: "LiteLLM bundled map", role: "Baseline", status: "healthy", lastMin: 1440 * 2, next: "on image update", models: 3568, changes: "-" },
    { name: "Provider model lists", role: "Per-account availability", status: "degraded", lastMin: 9, next: "in 51m", models: 58, changes: "Claude Pro: token invalid" },
    { name: "Artificial Analysis", role: "Benchmarks (display)", status: "healthy", lastMin: 600, next: "in 14h", models: 212, changes: "3 scores updated" },
  ],
  changes: [
    { min: 12, type: "added", model: "google/gemini-4-hydrogen", detail: "1.05M context, $1.50 / $7.50 per 1M" },
    { min: 12, type: "added", model: "github-copilot/gemini-4-hydrogen", detail: "available on Copilot Business" },
    { min: 72, type: "changed", model: "anthropic/claude-haiku-5-5", detail: "input price $0.12 to $0.10 per 1M" },
    { min: 1440 + 20, type: "added", model: "anthropic/claude-fable-5-2", detail: "1M context, reasoning efforts low to max" },
    { min: 1440 * 3, type: "removed", model: "openai/gpt-daybreak-red-preview", detail: "no longer listed by provider" },
  ],
  unknown: [{ model: "anthropic/claude-fable-5-2-20261114", firstSeenMin: 33, requests: 4, note: "Routable through anthropic/*; no metadata source lists it yet" }],
};

export const updates = {
  running: { version: "1.111.0", digest: "sha256:4c1e…a91f", since: "2026-11-14 09:12" },
  available: { version: "1.112.2", digest: "sha256:9b02…77d3", published: "2026-11-15", migration: false,
    checks: [ ["Extension-point tests", 48, 48], ["Conformance: pi multi-turn thinking + tools", 312, 312], ["Golden fixtures (Claude Code, Codex, pi, OpenAI SDK)", 806, 806],
      ["Catalog conversion + drift", 74, 74], ["Quota and sharing scenarios", 44, 43] ], failing: "quota-sharing/preemption-owner-reserve: guest admitted at 76% of window (expected rejection)" },
  history: [
    { version: "1.111.0", date: "2026-11-14", result: "applied", by: "Ben Miller" },
    { version: "1.110.4", date: "2026-11-03", result: "applied", by: "Ben Miller" },
    { version: "1.110.3", date: "2026-11-01", result: "rolled back", by: "health check", note: "streaming smoke test failed after start" },
    { version: "1.109.8", date: "2026-10-22", result: "applied", by: "Ben Miller" },
  ],
};

export const audit = [
  { min: 8, actor: "Ben Miller", action: "Changed global minimum owner reserve", target: "20% to 25%" },
  { min: 64, actor: "Ben Miller", action: "Moved user to group", target: "Daniel Okafor: data-science" },
  { min: 300, actor: "Priya Raman", action: "Updated share", target: "ChatGPT Pro: public 20% to 25%" },
  { min: 1440, actor: "Ben Miller", action: "Set per-user limit", target: "Lena Vogt: $400 / week" },
  { min: 1440 * 2, actor: "system", action: "Applied gateway image", target: "LiteLLM 1.111.0" },
  { min: 1440 * 4, actor: "Tomás Herrera", action: "Connected account", target: "Copilot Business" },
];

export const routing = {
  cooldowns: [
    { account: "a8", model: "deepseek-v4-pro", untilMin: 4, reason: "quota (429, retry-after 240 s)" },
    { account: "a2", model: "*", untilMin: 0.5, reason: "overloaded (503)" },
  ],
  sticky: { hitRate: 93.4, pins: 128, breaks: [["account in cooldown", 21], ["share limit reached", 9], ["account needs re-login", 6], ["concurrency cap", 3]] },
  aliases: [
    { alias: "coding-best", targets: ["anthropic/claude-opus-5-5", "openai-codex/gpt-6.1-sol", "gemini-cli/gemini-4-carbon"] },
    { alias: "fast", targets: ["anthropic/claude-haiku-5-5", "gemini-cli/gemini-3.8-flash", "zai/glm-5.3-flash"] },
  ],
};

export const policy = { defaultPublic: 20, minReserve: 25, providerCeilings: [["anthropic", 50], ["openai-codex", 50], ["github-copilot", 40]], defaultUserCap: "$150 / week",
  guestConcurrency: 2 };

export const NOW = now;

// What a member sees: only their own group (tenant).
export const groupUsers = users.filter((u) => u.group === me.group);
export const groupAccounts = accounts.filter((a) => groupOf(a.owner) === me.group);
