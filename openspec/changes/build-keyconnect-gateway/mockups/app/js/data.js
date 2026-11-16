// Mock data for the KeyConnect desktop app. Shapes mirror the server API the app will call.
export const me = { id: "u-ben", name: "Ben Miller", email: "ben.miller@northwind-labs.dev", groups: ["platform", "admins"] };

export const users = {
  "u-ben": { name: "Ben Miller" }, "u-priya": { name: "Priya Raman" }, "u-lena": { name: "Lena Vogt" },
  "u-tomas": { name: "Tomás Herrera" }, "u-kenji": { name: "Kenji Watanabe" }, "u-marta": { name: "Marta Kowalska" },
  "u-daniel": { name: "Daniel Okafor" }, "u-sofia": { name: "Sofia Lindqvist" },
};
export const first = (id) => (id === me.id ? "You" : users[id].name.split(" ")[0]);
export const initials = (id) => users[id].name.split(" ").map((p) => p[0]).join("");

export const providers = [
  { id: "anthropic", name: "Claude", short: "An", how: "browser" },
  { id: "codex", name: "ChatGPT", short: "Cx", how: "browser" },
  { id: "copilot", name: "GitHub Copilot", short: "GH", how: "device" },
  { id: "gemini", name: "Gemini", short: "Gm", how: "browser" },
  { id: "kimi", name: "Kimi", short: "Km", how: "browser" },
  { id: "zai", name: "Z.ai GLM", short: "Z", how: "browser" },
  { id: "apikey", name: "API key", short: "{}", how: "key" },
];

// Policy set by the admin.
export const policy = { minReserve: 40, maxGrant: 50, requestExpiryDays: 7, everyoneSeesEverything: true };

// window: { label, used (% of window), resetIn }; split = who used that `used` (sums to used).
// share: public %, grants [{ to: user id | "group:<name>", pct }]. myShare = what the viewer may use.
export const accounts = [
  { id: "a1", name: "Claude Max 20x", short: "An", owner: "u-ben", status: "active",
    windows: [{ label: "5-hour", used: 46, resetIn: "2 h 10 min", split: { owner: 30, grant: 9, public: 7 } },
              { label: "Weekly", used: 62, resetIn: "3 days", split: { owner: 41, grant: 12, public: 9 } }],
    share: { public: 20, grants: [{ to: "group:platform", pct: 15 }] } },
  { id: "a2", name: "GLM Coding Plan", short: "Z", owner: "u-ben", status: "active",
    windows: [{ label: "5-hour", used: 12, resetIn: "4 h 05 min", split: { owner: 12, grant: 0, public: 0 } }],
    share: { public: 0, grants: [] } },
  { id: "a3", name: "ChatGPT Pro", short: "Cx", owner: "u-priya", status: "active",
    windows: [{ label: "5-hour", used: 18, resetIn: "1 h 40 min", split: { owner: 12, grant: 0, public: 6 } }],
    share: { public: 25, grants: [] }, myShare: { pct: 25, via: "public", used: 6 } },
  { id: "a4", name: "Copilot Business", short: "GH", owner: "u-tomas", status: "active",
    windows: [{ label: "Month", used: 71, resetIn: "9 days", split: { owner: 51, grant: 8, public: 12 } }],
    share: { public: 20, grants: [{ to: "group:platform", pct: 10 }] }, myShare: { pct: 30, via: "public + platform", used: 22 } },
  { id: "a7", name: "Kimi Coding Plan", short: "Km", owner: "u-marta", status: "active",
    windows: [{ label: "5-hour", used: 9, resetIn: "3 h 20 min", split: { owner: 4, grant: 0, public: 5 } }],
    share: { public: 50, grants: [{ to: "u-ben", pct: 15 }] }, myShare: { pct: 65, via: "public + your grant", used: 3 } },
  { id: "a5", name: "Google AI Pro", short: "Gm", owner: "u-lena", status: "active",
    windows: [{ label: "Daily", used: 33, resetIn: "11 h", split: { owner: 33, grant: 0, public: 0 } }],
    share: { public: 0, grants: [{ to: "group:data-science", pct: 40 }] } },
  { id: "a6", name: "Claude Pro", short: "An", owner: "u-kenji", status: "needs_login",
    windows: [{ label: "5-hour", used: 0, resetIn: "", split: { owner: 0, grant: 0, public: 0 } }],
    share: { public: 15, grants: [] } },
  { id: "a8", name: "Claude Max 5x", short: "An", owner: "u-sofia", status: "active",
    windows: [{ label: "5-hour", used: 70, resetIn: "50 min", split: { owner: 70, grant: 0, public: 0 } }],
    share: { public: 0, grants: [] } },
];

export const incoming = [
  { id: "r1", from: "u-lena", account: "a1", pct: 20, duration: "1 week", note: "Migrating the billing service this week, my Pro plan keeps running out.", ago: "12 min ago" },
  { id: "r2", from: "u-daniel", account: "a2", pct: 10, duration: "Until revoked", note: "", ago: "1 h ago" },
];

export const outgoing = [
  { id: "o1", to: "u-lena", account: "a5", pct: 25, status: "pending", ago: "3 h ago" },
  { id: "o2", to: "u-marta", account: "a7", pct: 20, granted: 15, status: "granted", ago: "Yesterday" },
  { id: "o3", to: "u-sofia", account: "a8", pct: 10, status: "declined", ago: "2 days ago", reason: "Need all of it for a launch this week." },
];

export const tools = [
  { id: "pi", name: "pi", detail: "KeyConnect extension, models refresh live", on: true, state: "ok" },
  { id: "claude", name: "Claude Code", detail: "Configured, uses your key", on: true, state: "ok" },
  { id: "codex", name: "Codex CLI", detail: "Configured, uses your key", on: true, state: "ok" },
  { id: "opencode", name: "OpenCode", detail: "Not installed", on: false, state: "missing" },
];

export const keycloakGroups = [
  { name: "platform", members: 12, scope: "all" },
  { name: "data-science", members: 7, scope: "all" },
  { name: "contractors", members: 4, scope: "own" },
];

export const server = { url: "keyconnect.northwind-labs.dev", gateway: "1.74.3", update: "1.75.0", conformance: "48 of 48 passed", catalog: "Updated 12 min ago from models.dev", models: 412 };
