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

export const me = { id: "u1", name: "Ben Miller", email: "ben.miller@example.com", group: "platform", role: "admin" };

export const users = [
  me,
  { id: "u2", name: "Priya Raman", email: "priya.raman@example.com", group: "platform", role: "member", spend7d: 182.4 },
  { id: "u3", name: "Tomás Herrera", email: "tomas.herrera@example.com", group: "platform", role: "member", spend7d: 96.1 },
  { id: "u4", name: "Lena Vogt", email: "lena.vogt@example.com", group: "data-science", role: "member", spend7d: 241.7 },
  { id: "u5", name: "Kenji Watanabe", email: "kenji.watanabe@example.com", group: "platform", role: "member", spend7d: 12.3 },
  { id: "u6", name: "Marta Kowalska", email: "marta.kowalska@example.com", group: "design", role: "member", spend7d: 33.8 },
  { id: "u7", name: "Daniel Okafor", email: "daniel.okafor@example.com", group: "data-science", role: "member", spend7d: 140.2 },
  { id: "u8", name: "Sofia Lindqvist", email: "sofia.lindqvist@example.com", group: "design", role: "member", spend7d: 8.9 },
];
users[0].spend7d = 214.6;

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
  { id: "a1", provider: "anthropic", label: "Claude Max 20x", identity: "ben.miller@example.com", owner: "u1", plan: "subscription_window", status: "active",
    windows: [W("5-hour window", 46, 132, { owner: 30, grant: 9, public: 7 }), W("Weekly", 62, 3 * 1440 + 310, { owner: 41, grant: 12, public: 9 })],
    share: { mode: "percent", public: 30, reserve: 40, guestConcurrency: 2, grants: [{ type: "user", subject: "u3", pct: 15 }, { type: "user", subject: "u2", pct: 10 }] },
    tokenExpiresMin: 312, lastRefreshMin: 38, monthlyFee: 200, valueMonth: 1412.6, models: 6 },
  { id: "a2", provider: "openai-codex", label: "ChatGPT Pro", identity: "priya.raman@example.com", owner: "u2", plan: "subscription_window", status: "active",
    windows: [W("5-hour window", 18, 41, { owner: 12, grant: 0, public: 6 }), W("Weekly", 71, 1440 + 95, { owner: 52, grant: 0, public: 19 })],
    share: { mode: "percent", public: 25, reserve: 50, guestConcurrency: 2, grants: [] }, tokenExpiresMin: 6120, lastRefreshMin: 220, monthlyFee: 200, valueMonth: 968.2, models: 5 },
  { id: "a3", provider: "github-copilot", label: "Copilot Business", identity: "therrera (GitHub)", owner: "u3", plan: "subscription_requests", status: "active",
    windows: [W("Premium requests (month)", 70.7, 14 * 1440 + 600, { owner: 51, grant: 8, public: 11.7 })], requests: { used: 212, total: 300 },
    share: { mode: "percent", public: 20, reserve: 60, guestConcurrency: 1, grants: [{ type: "user", subject: "u1", pct: 10 }] }, tokenExpiresMin: 22, lastRefreshMin: 3, monthlyFee: 19, valueMonth: 288.4, models: 6 },
  { id: "a4", provider: "gemini-cli", label: "Google AI Pro", identity: "lena.vogt@gmail.com", owner: "u4", plan: "subscription_window", status: "expiring",
    windows: [W("Daily requests", 33, 620, { owner: 33, grant: 0, public: 0 })], share: { mode: "percent", public: 0, reserve: 100, guestConcurrency: 0, grants: [{ type: "user", subject: "u7", pct: 40 }] },
    tokenExpiresMin: 47, lastRefreshMin: 1440 * 5, monthlyFee: 20, valueMonth: 121.0, models: 4, warning: "Refresh token unused for 5 days. Keep-alive refresh scheduled in 12 minutes." },
  { id: "a5", provider: "anthropic", label: "Claude Pro", identity: "kenji.watanabe@example.com", owner: "u5", plan: "subscription_window", status: "needs_reauth",
    windows: [W("5-hour window", 0, 0, { owner: 0, grant: 0, public: 0 }), W("Weekly", 23, 4 * 1440, { owner: 23, grant: 0, public: 0 })],
    share: { mode: "percent", public: 15, reserve: 70, guestConcurrency: 1, grants: [] }, tokenExpiresMin: -95, lastRefreshMin: 1440 * 2, monthlyFee: 20, valueMonth: 64.3, models: 5,
    warning: "Refresh rejected by Anthropic (invalid_grant). Kenji was notified 1h 35m ago." },
  { id: "a6", provider: "openai", label: "OpenAI API (platform)", identity: "org-platform / proj platform", owner: "u1", plan: "metered", status: "active",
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
    tokenExpiresMin: null, monthlyFee: null, valueMonth: 58.1, models: 6 },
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
  { id: "k1", name: "pi on laptop", prefix: "sk-kc-7Hq2", created: "2026-09-02", lastUsedMin: 3, scope: "All my models", status: "active", spend7d: 141.2 },
  { id: "k2", name: "Claude Code workstation", prefix: "sk-kc-c91F", created: "2026-10-11", lastUsedMin: 52, scope: "anthropic/*", status: "active", spend7d: 66.9 },
  { id: "k3", name: "CI evaluation runner", prefix: "sk-kc-Zp0d", created: "2026-08-20", lastUsedMin: 1440 * 3, scope: "gpt-6-luna, glm-5.3-flash", status: "active", spend7d: 6.5, cap: "$20 / week" },
  { id: "k4", name: "old desktop", prefix: "sk-kc-Ab3x", created: "2026-04-14", lastUsedMin: 1440 * 41, scope: "All my models", status: "revoked", spend7d: 0 },
];

export const events = [
  { id: "e1", min: 4, kind: "cooldown", tone: "warn", icon: "clock", title: "DeepSeek API cooling down on deepseek-v4-pro", body: "Provider returned 429 with retry-after 240 s. Requests fail over to other accounts." },
  { id: "e2", min: 12, kind: "catalog", tone: "info", icon: "sparkles", title: "New model available: gemini-4-hydrogen", body: "Added from models.dev at 13:28. Usable through Google AI Pro and Copilot Business." },
  { id: "e3", min: 47, kind: "quota", tone: "warn", icon: "gauge", title: "ChatGPT Pro weekly window at 71%", body: "Your public share is 25%. Guests will be routed elsewhere after 75%." },
  { id: "e4", min: 95, kind: "reauth", tone: "danger", icon: "alert-triangle", title: "Claude Pro (Kenji Watanabe) needs re-login", body: "Refresh rejected with invalid_grant. Shared capacity from this account is paused." },
  { id: "e5", min: 180, kind: "refresh", tone: "ok", icon: "refresh", title: "Claude Max 20x token refreshed", body: "Keep-alive refresh succeeded. Next refresh in 4h 12m." },
];

// Share requests waiting for the signed-in user. The web client only shows the count; they are answered in the desktop app.
export const openAsks = 2;

// Group sharing rules (Keycloak group attribute `keyconnect.sharing`, percents in multiples of 5): highest "stop others
// at" an owner may pick, the limit a new account starts with, the biggest single gift (% of a window, or of the weekly budget on
// dollar plans), how long
// an open ask lives, the leftover safety margin, optional per-provider caps on highestLimit.
export const policy = { highestLimit: 80, defaultLimit: 60, biggestGift: 50, askExpiryDays: 7, leftoverMargin: 0.5, providerHighestLimit: {} };

// Desktop app sessions for the account menu's "Signed-in devices" (label sent by the app at sign-in, editable).
export const devices = [
  { id: "d1", label: "Ben's MacBook Pro", os: "macOS", lastActiveMin: 2, location: "Berlin, DE", ip: "203.0.113.24" },
  { id: "d2", label: "BUILD-WS-07", os: "Windows", lastActiveMin: 60 * 5, location: "Berlin, DE", ip: "198.51.100.7" },
  { id: "d3", label: "ben-thinkpad", os: "Linux", lastActiveMin: 1440 * 12, location: "Lisbon, PT", ip: "192.0.2.181" },
];

// What a member sees: only their own group (tenant).
export const groupUsers = users.filter((u) => u.group === me.group);
export const groupAccounts = accounts.filter((a) => groupOf(a.owner) === me.group);
