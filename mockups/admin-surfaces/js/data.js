// Fixtures for both admin surfaces. One story across them: Johnny, Derek and Ben share Claude accounts in
// "platform"; Bob has none and lives on the spare tokens; Derek is on holiday; Priya has a gift from Ben.
// Times are minutes from "now" (Tuesday 10:00) so every view agrees.

export const NOW_LABEL = "Tue 10:00";

export const GROUPS = [
  { id: "g-platform", name: "platform", members: 9 },
  { id: "g-design", name: "design", members: 4 },
  { id: "g-data", name: "data", members: 6 },
];

export const PEOPLE = [
  { id: "u-ana", name: "Ana Kovacs", email: "ana.kovacs@northwind.dev", home: "platform", askOnly: [], roles: ["group-admin"], lastActive: 3 },
  { id: "u-ben", name: "Ben Okafor", email: "ben.okafor@northwind.dev", home: "platform", askOnly: [], roles: ["admin"], lastActive: 12 },
  { id: "u-bob", name: "Bob Lindqvist", email: "bob.lindqvist@northwind.dev", home: "platform", askOnly: [], roles: [], lastActive: 1 },
  { id: "u-johnny", name: "Johnny Reyes", email: "johnny.reyes@northwind.dev", home: "platform", askOnly: [], roles: [], lastActive: 4 },
  { id: "u-derek", name: "Derek Hale", email: "derek.hale@northwind.dev", home: "platform", askOnly: [], roles: [], lastActive: 60 * 24 * 6 },
  { id: "u-priya", name: "Priya Nair", email: "priya.nair@northwind.dev", home: "platform", askOnly: [], roles: [], lastActive: 25 },
  { id: "u-mei", name: "Mei Tanaka", email: "mei.tanaka@northwind.dev", home: "platform", askOnly: [], roles: [], lastActive: 60 * 3 },
  { id: "u-kenji", name: "Kenji Mori", email: "kenji.mori@northwind.dev", home: "design", askOnly: ["platform"], roles: ["group-admin"], lastActive: 40 },
  { id: "u-sofia", name: "Sofia Brandt", email: "sofia.brandt@northwind.dev", home: "design", askOnly: [], roles: [], lastActive: 90 },
  { id: "u-tomas", name: "Tomás Silva", email: "tomas.silva@northwind.dev", home: "data", askOnly: [], roles: [], lastActive: 15 },
  { id: "u-lea", name: "Lea Roth", email: "lea.roth@northwind.dev", home: "platform", askOnly: [], roles: [], lastActive: null },
];
const SHARED = { id: null, name: "Shared with all groups", email: "", home: "all", askOnly: [], roles: [] };
export const person = (id) => (id == null ? SHARED : PEOPLE.find((p) => p.id === id));

export const PROVIDERS = {
  anthropic: { name: "Claude", short: "An" },
  chatgpt: { name: "ChatGPT", short: "Ch" },
  openai: { name: "OpenAI API", short: "Oa" },
  glm: { name: "Z.ai GLM Coding Plan", short: "Gl" },
  copilot: { name: "GitHub Copilot", short: "Gh" },
  gemini: { name: "Gemini", short: "Ge" },
  deepseek: { name: "DeepSeek", short: "Ds" },
};

export const MODELS = [
  { id: "anthropic/claude-sonnet-4-5", label: "claude-sonnet-4-5" },
  { id: "openai/gpt-5", label: "gpt-5" },
  { id: "glm/glm-4.6", label: "glm-4.6" },
];

// windows: { name, used, resetIn (min), length }. Percent plans only. Gifts: { to, pct, used, approved }.
export const ACCOUNTS = [
  {
    id: "a-johnny-max", name: "Claude Max", provider: "anthropic", plan: "subscription_window", tier: "Max 5x",
    owner: "u-johnny", group: "platform", status: "active", sharing: true, limit: 70, leftovers: false,
    capacity: 200000, pins: 1, inflight: 0, models: ["anthropic/claude-sonnet-4-5"],
    windows: [{ name: "5-hour", used: 8, resetIn: 190 }, { name: "Weekly", used: 20, resetIn: 60 * 52 }], gifts: [],
  },
  {
    id: "a-derek-pro", name: "Claude Pro", provider: "anthropic", plan: "subscription_window", tier: "Pro",
    owner: "u-derek", group: "platform", status: "active", sharing: true, limit: 70, leftovers: false,
    capacity: 10000, pins: 0, inflight: 0, models: ["anthropic/claude-sonnet-4-5"],
    windows: [{ name: "5-hour", used: 0, resetIn: 240 }, { name: "Weekly", used: 45, resetIn: 360 }], gifts: [],
  },
  {
    id: "a-ben-max20", name: "Claude Max 20x", provider: "anthropic", plan: "subscription_window", tier: "Max 20x",
    owner: "u-ben", group: "platform", status: "active", sharing: true, limit: 60, leftovers: true,
    capacity: 400000, pins: 3, inflight: 2, models: ["anthropic/claude-sonnet-4-5"],
    windows: [{ name: "5-hour", used: 50, resetIn: 60 }, { name: "Weekly", used: 16, resetIn: 60 * 24 * 5 }],
    gifts: [{ id: "gift-1", to: "u-priya", pct: 20, used: 8, approved: "Nov 28", every: "week" }],
  },
  {
    id: "a-copilot", name: "Copilot Business", provider: "copilot", plan: "rate_limited", tier: "Business",
    owner: "u-johnny", group: "platform", status: "active", sharing: true, limit: null, leftovers: false,
    capacity: null, pins: 0, inflight: 4, slots: 10, models: ["anthropic/claude-sonnet-4-5", "openai/gpt-5"],
    windows: [], gifts: [],
  },
  {
    id: "a-ana-gpt", name: "GPT Team", provider: "chatgpt", plan: "subscription_window", tier: "Team",
    owner: "u-ana", group: "platform", status: "active", sharing: true, limit: 60, leftovers: false,
    capacity: 90000, pins: 0, inflight: 0, models: ["openai/gpt-5"],
    windows: [{ name: "Weekly", used: 62, resetIn: 60 * 26 }], gifts: [],
  },
  {
    id: "a-ben-key", name: "OpenAI key", provider: "openai", plan: "metered", tier: "$50 per week",
    owner: "u-ben", group: "platform", status: "active", sharing: true, limit: 40, leftovers: false,
    capacity: null, pins: 0, inflight: 0, budget: 50, spent7d: 19.8, price: { in: 1.25, out: 10 }, models: ["openai/gpt-5"], windows: [], gifts: [],
  },
  {
    id: "a-shared-deepseek", name: "Company DeepSeek key", provider: "deepseek", plan: "metered", tier: "$200 per week",
    owner: null, shared: true, keyEnd: "7f2c", group: "all", status: "active", sharing: true, limit: null, leftovers: false,
    capacity: null, pins: 0, inflight: 1, budget: 200, spent7d: 61.4, price: { in: 0.27, out: 1.1 }, models: ["deepseek/deepseek-chat"], windows: [], gifts: [],
    groupCap: null /* even split */, groupSpent: { platform: 38.2, design: 14.9, data: 8.3 },
  },
  { // a sign-in shared with all groups (design D30): a realm admin manages it; here it expired
    id: "a-shared-chatgpt", name: "Company ChatGPT", provider: "chatgpt", plan: "subscription_window", tier: "Team plan",
    owner: null, shared: true, managedBy: "u-ben", group: "all", status: "refresh_failing", failingSince: "08:42", renewed: "today 07:42", sharing: true, limit: null, leftovers: false,
    capacity: 100000, pins: 0, inflight: 0, models: [], windows: [{ name: "5-hour", used: 34, resetIn: 110 }, { name: "Weekly", used: 41, resetIn: 60 * 80 }], gifts: [],
    groupCap: null, groupSpent: { platform: 22, design: 12, data: 7 },
  },
  {
    id: "a-priya-glm", name: "GLM Coding Plan", provider: "glm", plan: "subscription_window", tier: "Pro",
    owner: "u-priya", group: "platform", status: "refresh_failing", failingSince: "08:42", sharing: true, limit: 60,
    leftovers: false, capacity: 50000, pins: 0, inflight: 0, models: ["glm/glm-4.6"],
    windows: [{ name: "5-hour", used: 12, resetIn: 130 }], gifts: [],
  },
  {
    id: "a-kenji-gemini", name: "Gemini Pro", provider: "gemini", plan: "subscription_window", tier: "AI Pro",
    owner: "u-kenji", group: "design", status: "active", sharing: true, limit: 60, leftovers: true,
    capacity: 60000, pins: 1, inflight: 0, models: ["google/gemini-2.5-pro"],
    windows: [{ name: "Daily", used: 30, resetIn: 600 }], gifts: [],
  },
  {
    id: "a-tomas-claude", name: "Claude", provider: "anthropic", plan: "subscription_window", tier: "Pro",
    owner: "u-tomas", group: "data", status: "admin_disabled", sharing: false, limit: 60, leftovers: false,
    capacity: 10000, pins: 0, inflight: 0, models: ["anthropic/claude-sonnet-4-5"],
    windows: [{ name: "5-hour", used: 3, resetIn: 200 }, { name: "Weekly", used: 10, resetIn: 60 * 70 }], gifts: [],
  },
  { // a group account (D24): no owner; it belongs to design, Kenji (its group admin) connected it in the web client
    id: "a-design-claude", name: "Design team Claude", provider: "anthropic", plan: "subscription_window", tier: "Max 5x",
    owner: null, groupAccount: true, managedBy: "u-kenji", group: "design", status: "active", sharing: true, limit: 100, leftovers: false,
    capacity: 100000, pins: 0, inflight: 0, models: ["anthropic/claude-sonnet-4-5"],
    windows: [{ name: "5-hour", used: 18, resetIn: 150 }, { name: "Weekly", used: 33, resetIn: 60 * 50 }], gifts: [],
  },
];

export const RULES = {
  platform: {
    highestLimit: 80, defaultLimit: 60, biggestGift: 50, leftoverMargin: 50, askExpiryDays: 7,
    providerHighestLimit: { anthropic: 70 },
    sortKeys: ["reset", "headroom", "planType", "provider", "owner"],
    spareOrder: null, // null = realm default
    spareMovable: true, // members may move the group's spare tokens in their queue
  },
  design: {
    highestLimit: 80, defaultLimit: 60, biggestGift: 50, leftoverMargin: 50, askExpiryDays: 7,
    providerHighestLimit: {}, sortKeys: ["reset", "headroom", "planType", "provider", "capacity", "owner"], spareOrder: null, spareMovable: true,
  },
  data: {
    highestLimit: 70, defaultLimit: 50, biggestGift: 30, leftoverMargin: 50, askExpiryDays: 14,
    providerHighestLimit: {}, sortKeys: ["reset", "headroom"], spareOrder: null, spareMovable: true,
  },
};

export const REALM_DEFAULT_ORDER = [{ key: "reset", dir: "asc" }, { key: "headroom", dir: "desc" }];

export const INVITES = [
  { id: "inv-1", group: "platform", who: "u-tomas", by: "u-ana", status: "pending", sent: "Mon 16:20", expires: "in 6 days" },
  { id: "inv-2", group: "platform", who: "u-sofia", by: "u-ana", status: "declined", sent: "Nov 30", expires: "" },
  { id: "inv-3", group: "platform", who: "u-kenji", by: "u-ana", status: "accepted", sent: "Nov 21", expires: "" },
];

export const ASKS = [
  { from: "u-bob", to: "u-johnny", account: "a-johnny-max", pct: 20, duration: "1 week", status: "Waiting", sent: "Today 09:12" },
  { from: "u-mei", to: "u-ben", account: "a-ben-max20", pct: 10, duration: "1 day", status: "Said no", sent: "Mon 11:03" },
];

export const AUDIT = [
  { t: "Today 09:58", actor: "Ben Okafor", source: "LiteLLM plugin", group: "data", action: "Account paused", subject: "Tomás Silva · Claude", before: "active", after: "paused by an admin" },
  { t: "Today 09:31", actor: "Ana Kovacs", source: "web (group admin)", group: "design", action: "Invite link revoke", subject: "il-q71", before: "live", after: "not allowed: another group", outcome: "refused" },
  { t: "Today 09:20", actor: "Lea Roth", source: "web", group: "platform", action: "Joined through invite link", subject: "Ana Kovacs's link of Mon 09:12", before: "", after: "member of platform" },
  { t: "Today 09:12", actor: "Bob Lindqvist", source: "desktop", group: "platform", action: "Ask sent", subject: "Johnny Reyes · Claude Max", before: "", after: "20% for 1 week" },
  { t: "Mon 16:20", actor: "Ana Kovacs", source: "web (group admin)", group: "platform", action: "Invite sent", subject: "Tomás Silva", before: "", after: "ask-only, pending" },
  { t: "Mon 15:02", actor: "Ana Kovacs", source: "web (group admin)", group: "platform", action: "Spare order changed", subject: "platform", before: "Most room left first", after: "Expiring tokens first" },
  { t: "Mon 11:45", actor: "reconcile", source: "reconcile", group: "design", action: "Drift corrected", subject: "Sofia Brandt · laptop", before: "rpm 600", after: "rpm 60" },
  { t: "Mon 11:40", actor: "Unknown admin", source: "LiteLLM admin site", group: "design", action: "Key limit edited", subject: "Sofia Brandt · laptop", before: "rpm 60", after: "rpm 600" },
  { t: "Mon 09:31", actor: "sync", source: "sync", group: "data", action: "Gift clamped", subject: "Tomás Silva → Mei Tanaka · gift", before: "35%", after: "30%" },
  { t: "Mon 09:30", actor: "Ben Okafor", source: "LiteLLM plugin", group: "data", action: "Sharing rule changed", subject: "data · biggest gift", before: "50%", after: "30%" },
  { t: "Nov 30", actor: "Sofia Brandt", source: "web", group: "platform", action: "Invite declined", subject: "Sofia Brandt", before: "pending", after: "declined" },
  { t: "Nov 28", actor: "Ben Okafor", source: "desktop", group: "platform", action: "Gift given", subject: "Ben Okafor → Priya Nair · Claude Max 20x", before: "", after: "20% every week" },
  { t: "Nov 21", actor: "Kenji Mori", source: "web", group: "platform", action: "Invite accepted", subject: "Kenji Mori", before: "pending", after: "ask-only member" },
];
