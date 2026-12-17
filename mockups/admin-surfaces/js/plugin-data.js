// Fixtures for the plugin pages added on top of the four core pages (keys, people, models, health,
// no-drop, gifts and asks, drift and alerts); usage lives in the web client's metrics. Same people and accounts as data.js.

export const KEYS = [
  { id: "k-1", name: "laptop", owner: "u-bob", group: "platform", created: "Nov 12", lastUsed: "2 min ago", status: "active" },
  { id: "k-2", name: "ci-runner", owner: "u-ana", group: "platform", created: "Oct 30", lastUsed: "1 h ago", status: "active" },
  { id: "k-3", name: "laptop", owner: "u-sofia", group: "design", created: "Nov 02", lastUsed: "Mon 11:40", status: "active" },
  { id: "k-4", name: "desktop app", owner: "u-johnny", group: "platform", created: "Sep 18", lastUsed: "4 min ago", status: "active" },
  { id: "k-5", name: "old laptop", owner: "u-mei", group: "platform", created: "Jun 03", lastUsed: "41 days ago", status: "suspended" },
  { id: "k-6", name: "notebook", owner: "u-tomas", group: "data", created: "Nov 20", lastUsed: "15 min ago", status: "active" },
  { id: "k-7", name: "desktop app", owner: "u-kenji", group: "design", created: "Oct 08", lastUsed: "40 min ago", status: "active" },
];

export const MODEL_CATALOG = [
  { id: "anthropic/claude-sonnet-4-5", ctx: "200k" },
  { id: "anthropic/claude-opus-4-1", ctx: "200k" },
  { id: "openai/gpt-5", ctx: "400k" },
  { id: "glm/glm-4.6", ctx: "200k" },
  { id: "gemini/gemini-2.5-pro", ctx: "1M" },
  { id: "copilot/gpt-4.1", ctx: "128k" },
];

export const HEALTH = {
  components: [
    { name: "LiteLLM", detail: "1.109.1 · 1 worker", state: "ok" },
    { name: "keyconnect-api", detail: "gate, sync, reconcile", state: "ok" },
    { name: "Keycloak", detail: "realm keyconnect", state: "ok" },
    { name: "Redis", detail: "routing state", state: "ok" },
    { name: "Postgres", detail: "audit, usage", state: "ok" },
  ],
  providers: [
    { provider: "anthropic", accounts: 4, errors: "0.2%", p95: "4.1 s", refresh: "ok" },
    { provider: "chatgpt", accounts: 1, errors: "0.0%", p95: "3.2 s", refresh: "ok" },
    { provider: "openai", accounts: 1, errors: "0.1%", p95: "2.7 s", refresh: "ok" },
    { provider: "glm", accounts: 1, errors: "1.4%", p95: "5.9 s", refresh: "failing" },
    { provider: "copilot", accounts: 1, errors: "0.0%", p95: "1.9 s", refresh: "ok" },
    { provider: "gemini", accounts: 1, errors: "0.3%", p95: "3.8 s", refresh: "ok" },
  ],
};

export const FAILOVERS = [
  { t: "Today 09:41", who: "u-bob", from: "Claude Max (Johnny Reyes)", to: "Claude Pro (Derek Hale)", why: "Owner's 70% limit reached", turn: "Mid-conversation, signatures kept" },
  { t: "Today 08:15", who: "u-priya", from: "Claude Max 20x (gift)", to: "GLM Coding Plan", why: "Gift used up this week", turn: "New conversation" },
  { t: "Mon 17:02", who: "u-mei", from: "Claude Max 20x (Ben Okafor)", to: "Claude Pro (Derek Hale)", why: "5-hour window at the limit", turn: "Mid-conversation, signatures kept" },
  { t: "Mon 14:30", who: "u-sofia", from: "Gemini Pro (Kenji Mori)", to: "none", why: "No account had room", turn: "429 keyconnect_no_room, retry in 2h 10m" },
  { t: "Mon 10:05", who: "u-bob", from: "Claude Pro (Derek Hale)", to: "none", why: "Every Claude account at its limit for others", turn: "429 keyconnect_no_room, retry in 1h 40m" },
];

export const ALERTS = [
  { sev: "warn", title: "GLM Coding Plan: token refresh failing", detail: "Priya Nair's account, since Mon 22:10. Closed to others; Priya keeps being retried.", since: "12 h" },
  { sev: "info", title: "Derek Hale inactive for 6 days", detail: "His Claude Pro still serves platform's spare tokens.", since: "6 d" },
];

// What LiteLLM's own pages would do if an admin tried them; the gate answers before LiteLLM sees the request.
export const REFUSAL_DEMOS = [
  { id: "key", page: "Virtual Keys", button: "Create key", method: "POST", path: "/key/generate", where: "Keys" },
  { id: "team", page: "Teams", button: "Edit team budget", method: "POST", path: "/team/update", where: "Groups and rules" },
  { id: "user", page: "Internal Users", button: "Invite user", method: "POST", path: "/user/new", where: "People" },
  { id: "ag", page: "Access Groups", button: "Create access group", method: "POST", path: "/v1/access_group", where: "Model catalog" },
];

export const REFUSED = [
  { t: "Mon 11:39", who: "Sofia Brandt", method: "POST", path: "/key/update", page: "Virtual Keys" },
  { t: "Nov 29", who: "Ben Okafor", method: "POST", path: "/team/member_add", page: "Teams" },
];

// Models page: KeyConnect-managed aliases (same family only) and the cost map it serves to LiteLLM.
export const ALIASES = [
  { alias: "claude", target: "anthropic/claude-sonnet-4-5" },
  { alias: "gpt", target: "openai/gpt-5" },
];
export const COST_MAP = { version: "2026-12-16 09:00", source: "models.dev", models: 214 };

// Providers page: provider-wide settings and state (per-provider sharing limit is per group, on Groups).
export const PROVIDER_STATE = {
  anthropic: { paused: false }, chatgpt: { paused: false }, openai: { paused: false },
  glm: { paused: false }, copilot: { paused: false }, gemini: { paused: false }, deepseek: { paused: false },
};

// Health: one list of checks. Diagnostics are codes, times and latency only (admin-plugin "Health diagnostics are
// safe to show"); raw errors stay in the server log under the correlation id.
export const CHECKS = [
  { id: "litellm", name: "LiteLLM", ok: true, line: "Ready, 1 worker", diag: [["Check", "/health/readiness"], ["Latency", "38 ms"], ["Last success", "12 s ago"]] },
  { id: "api", name: "keyconnect-api", ok: true, line: "Gate, sync and reconcile running", diag: [["Latency", "4 ms"], ["Last success", "12 s ago"]] },
  { id: "keycloak", name: "Keycloak sign-in", ok: true, line: "Sign-in page and tokens answering", diag: [["Latency", "21 ms"], ["Last success", "12 s ago"]] },
  { id: "postgres", name: "Postgres", ok: true, line: "Audit and usage store", diag: [["Latency", "3 ms"], ["Last success", "12 s ago"]] },
  { id: "redis", name: "Redis", ok: true, line: "Routing state", diag: [["Latency", "1 ms"], ["Last success", "12 s ago"]] },
  { id: "sync", name: "LiteLLM teams", ok: true, line: "Every group has its LiteLLM team", diag: [["Groups", "3"], ["Teams", "3"], ["Last change", "3 min ago"]] },
  { id: "reconcile", name: "Reconcile", ok: true, line: "Last run 2 min ago, nothing to repair", diag: [["Runs every", "5 minutes"], ["Last run", "2 min ago"], ["Repairs", "0"]] },
  { id: "refresh", name: "Provider sign-ins", ok: false, code: "auth_failed", line: "1 account can't refresh its sign-in", diag: [["Code", "auth_failed"], ["Account", "Priya Nair · GLM Coding Plan"], ["Failing since", "Mon 22:10"], ["Last success", "Mon 21:55"], ["Effect", "Closed to others; Priya keeps being retried"], ["Correlation id", "kc-7Q2M-81F4"]] },
  { id: "refused", name: "Edits refused on LiteLLM's pages", ok: false, code: "drift", line: "2 saves blocked, nothing reached LiteLLM", refused: true, diag: [] },
  { id: "versions", name: "Versions", ok: true, line: "LiteLLM 1.109.1, KeyConnect 0.4.0", versions: true, diag: [] },
  { id: "router", name: "Router settings", ok: true, line: "From the server configuration in git, read-only", router: true, diag: [] },
];

// Groups page: invite links (group-administration "Group admin creates invite links"). The token is shown once at
// creation and stored only as a hash, so the list shows the link id, never the link.
export const INVITE_LINKS = [
  { id: "il-8k2", group: "platform", by: "u-ana", created: "Mon 09:12", expires: "in 6 days", uses: 3, max: 10, status: "live" },
  { id: "il-3fd", group: "platform", by: "u-ben", created: "Nov 28", expires: "expired Dec 5", uses: 1, max: 5, status: "expired" },
  { id: "il-q71", group: "design", by: "u-kenji", created: "Tue 14:40", expires: "in 2 days", uses: 0, max: null, status: "live" },
];
export const REALM_INVITE_MAX_DAYS = 7;
// One rule for realm and group admins (group-administration "Group admin creates invite links").
export const INVITE_DAYS = [["1h", "1 hour"], ["1", "1 day"], ["7", "7 days"], ["14", "14 days"], ["30", "30 days"]]
  .filter(([v]) => v === "1h" || Number(v) <= REALM_INVITE_MAX_DAYS);
export const INVITE_USES = [["1", "1 person"], ["5", "5 people"], ["10", "10 people"], ["25", "25 people"], ["50", "50 people"], ["", "No limit"]];

// Health page: versions and the router values set in git (read-only here).
export const VERSIONS = [
  { name: "LiteLLM", v: "1.109.1", note: "pinned image, conformance passed" },
  { name: "KeyConnect", v: "0.4.0", note: "plugin and keyconnect-api" },
  { name: "Last reconcile", v: "2 min ago", note: "runs every 5 minutes" },
];
export const ROUTER_SETTINGS = [
  ["Retries", "1, on another account", "num_retries"],
  ["Request timeout", "600 s", "timeout"],
  ["Cooldown after an error", "60 s, doubling to 15 min", "KeyConnect cooldown"],
  ["Conversations", "stay on their account while it has room", "pinning"],
  ["Response cache", "off", "no-cache on every request"],
];
