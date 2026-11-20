// Mock data for the KeyConnect desktop app. Shapes mirror the server API the app will call.
// Groups are isolated tenants: everything below is the viewer's own group.
export const me = { id: "u-ben", name: "Ben Miller", email: "ben.miller@example.com", group: "platform" };

export const users = {
  "u-ben": { name: "Ben Miller" }, "u-priya": { name: "Priya Raman" }, "u-tomas": { name: "Tomás Herrera" }, "u-kenji": { name: "Kenji Watanabe" },
};
export const first = (id) => (id === me.id ? "You" : users[id].name.split(" ")[0]);
export const initials = (id) => users[id].name.split(" ").map((p) => p[0]).join("");

export const providers = [
  { id: "anthropic", name: "Claude", short: "C", how: "browser", site: "claude.ai" },
  { id: "codex", name: "ChatGPT", short: "C", how: "browser", site: "chatgpt.com" },
  { id: "copilot", name: "GitHub Copilot", short: "GH", how: "device" },
  { id: "gemini", name: "Gemini", short: "Gm", how: "browser" },
  { id: "kimi", name: "Kimi", short: "Km", how: "browser" },
  { id: "zai", name: "Z.ai GLM", short: "Z", how: "browser" },
  { id: "apikey", name: "API key", short: "{}", how: "key" },
];

// Rules set by the admin: the highest "stop others at" an owner may pick, the biggest gift, ask expiry.
export const policy = { maxLimit: 80, maxGift: 50, askExpiryDays: 7 };

// name: the account name (title; default "Claude", "Claude 2", never the email); provider and plan show under it,
// email only to the owner.
// window: { label, used (% of window), resetIn }; split = who used that `used` (sums to used):
// owner, grant (people the owner gives tokens to), public (the rest of the group).
// share: { open: group may use it, limit: others stop at this % used, spare: give away what the owner
// can't use before the reset, gives: [{ to, pct }] rolling gifts per window }. myShare = gift to the viewer.
export const accounts = [
  { id: "a1", name: "Claude", provider: "Claude", plan: "Ultra", email: "ben@claude.example", short: "C", owner: "u-ben", status: "active",
    windows: [{ label: "5-hour", used: 46, resetIn: "2 h 10 min", split: { owner: 30, grant: 9, public: 7 } },
              { label: "Weekly", used: 62, resetIn: "3 days", split: { owner: 41, grant: 12, public: 9 } }],
    share: { open: true, limit: 60, spare: true, gives: [{ to: "u-tomas", pct: 15 }] } },
  { id: "a2", name: "Side projects", provider: "Z.ai GLM", plan: null, short: "Z", owner: "u-ben", status: "active",
    windows: [{ label: "5-hour", used: 12, resetIn: "4 h 05 min", split: { owner: 12, grant: 0, public: 0 } }],
    share: { open: false, limit: 60, spare: false, gives: [] } },
  { id: "a3", name: "ChatGPT", provider: "ChatGPT", plan: "Pro", short: "C", owner: "u-priya", status: "active",
    windows: [{ label: "5-hour", used: 18, resetIn: "1 h 40 min", split: { owner: 12, grant: 0, public: 6 } }],
    share: { open: true, limit: 60, spare: true, gives: [{ to: "u-ben", pct: 25 }] }, myShare: { pct: 25, used: 6, ends: null } },
  { id: "a4", name: "Work", provider: "GitHub Copilot", plan: "Business", short: "G", owner: "u-tomas", status: "active",
    windows: [{ label: "Month", used: 71, resetIn: "9 days", split: { owner: 51, grant: 8, public: 12 } }],
    share: { open: true, limit: 60, spare: true, gives: [{ to: "u-ben", pct: 10 }] }, myShare: { pct: 10, used: 7, ends: "in 2 days" } },
  { id: "a5", name: "Gemini", provider: "Gemini", plan: "AI Pro", short: "G", owner: "u-kenji", status: "active",
    windows: [{ label: "Daily", used: 33, resetIn: "11 h", split: { owner: 33, grant: 0, public: 0 } }],
    share: { open: false, limit: 60, spare: false, gives: [] } },
  { id: "a6", name: "Claude", provider: "Claude", plan: "Pro", short: "C", owner: "u-kenji", status: "needs_login",
    windows: [{ label: "5-hour", used: 0, resetIn: "", split: { owner: 0, grant: 0, public: 0 } }],
    share: { open: true, limit: 60, spare: true, gives: [] } },
  { id: "a8", name: "Claude 2", provider: "Claude", plan: "Max", short: "C", owner: "u-priya", status: "active",
    windows: [{ label: "5-hour", used: 70, resetIn: "50 min", split: { owner: 70, grant: 0, public: 0 } }],
    share: { open: false, limit: 60, spare: false, gives: [] } },
];

// The viewer's queue: where tokens come from, in order. Own accounts, then gifts in the order they were
// approved (a new gift joins the end, an ended gift leaves). The group's spare tokens are always last.
export const chain = ["a2", "a1", "a4", "a3"];

export const incoming = [
  { id: "r1", from: "u-priya", account: "a1", pct: 20, duration: "1 week", note: "Migrating the billing service this week, my Claude keeps running out.", ago: "12 min ago" },
  { id: "r2", from: "u-kenji", account: "a2", pct: 10, duration: "Until stopped", note: "", ago: "1 h ago" },
];

export const outgoing = [
  { id: "o1", to: "u-kenji", account: "a5", pct: 25, status: "pending", ago: "3 h ago" },
  { id: "o2", to: "u-tomas", account: "a4", pct: 15, granted: 10, status: "granted", ago: "Yesterday" },
  { id: "o3", to: "u-priya", account: "a8", pct: 10, status: "declined", ago: "2 days ago", reason: "Need all of it for a launch this week." },
];

export const server = { url: "keyconnect.example.com", endpoint: "https://keyconnect.example.com/v1", key: "sk-kc-7Hq2mV9xR4tLwP0e", gateway: "1.74.3", update: "1.75.0", conformance: "48 of 48 passed", catalog: "Updated 12 min ago from models.dev", models: 412 };
