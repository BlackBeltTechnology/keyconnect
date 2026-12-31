// L3 seam for the built KeyConnect plugin without a stack: serves server/web/dist/kc-plugin through page.route and
// answers /kc-plugin/api/* from a stateful fake with the shapes of keyconnect-api's plugin routes (server/api
// routes/plugin). People are the @northwind.dev fixture story of the approved mock. Build first: npm run build in
// server/web. The stack L3 (plugin.spec.ts) drives the real API.
import { readFileSync, existsSync } from "node:fs";
import { dirname, extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import type { Page, Route } from "@playwright/test";

export const ORIGIN = "https://gateway.northwind.test";
const DIST = join(dirname(fileURLToPath(import.meta.url)), "../../server/web/dist/kc-plugin");
// The plugin page's policy (server/api security/headers.py): the built page is served with it, so a blocked style or
// script shows up here and not first in production.
const CSP = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self' https://elsewhere.example.com";
const TYPES: Record<string, string> = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".png": "image/png", ".ico": "image/x-icon" };

type Json = Record<string, any>;
// ~120 models of 6 makers with their routes, from the approved mock's fixture (models-data.js), in the API's shape
const CATALOG = JSON.parse(readFileSync(join(dirname(fileURLToPath(import.meta.url)), "plugin-models.json"), "utf8")) as { models: Json[]; makers: Json; routes: Json };
const GATEWAY = { timeout: 600, stream_timeout: 120 };
const KEY_HEADERS = ["authorization", "proxy-authorization", "x-api-key", "api-key", "x-goog-api-key", "cookie", "chatgpt-account-id", "openai-organization", "openai-project"];
const OUR_HEADERS = ["user-agent", "x-app", "anthropic-beta", "anthropic-version", "host", "content-length", "content-type", "transfer-encoding", "connection", "te", "upgrade", "keep-alive", "accept-encoding", "forwarded"];
const OUR_PREFIXES = ["x-forwarded-", "x-kc-", "x-keyconnect-", "x-litellm-", "litellm-"];
const iso = (minsAgo = 0) => new Date(Date.now() - minsAgo * 60000).toISOString();
const later = (mins: number) => new Date(Date.now() + mins * 60000).toISOString();
const DEFAULT_ORDER = [{ key: "reset", dir: "asc" }, { key: "headroom", dir: "desc" }];
const RULES = { highestLimit: 80, defaultLimit: 50, biggestGift: 50, leftoverMargin: 10, askExpiryDays: 7, providerHighestLimit: {}, sortKeys: ["reset", "headroom", "planType", "provider", "capacity", "owner"], spareOrder: DEFAULT_ORDER };

// "Add shared provider" (D30): the picker's catalogue in the shape of GET /providers/catalogue
const key = { name: "api_key", label: "API key", kind: "secret", required: true, hint: null, options: null };
const CATALOGUE: Json[] = [
  ...([["anthropic", "Claude", "paste"], ["chatgpt", "ChatGPT", "device"], ["copilot", "GitHub Copilot", "device"], ["gemini", "Gemini", "paste"], ["kimi", "Kimi", "device"]] as const)
    .map(([id, name, sign_in]) => ({ id, name, sign_in, terms: true, needs_weekly_budget: false, popular: null, fields: [] })),
  ...["Anthropic API", "OpenAI API", "DeepSeek", "Mistral", "OpenRouter", "Google AI Studio", "xAI", "Groq", "Azure", "Amazon Bedrock", "Z.ai GLM Coding Plan", "Z.ai API", "Moonshot"].map((name, i) => ({
    id: { "Google AI Studio": "gemini_api", "Amazon Bedrock": "bedrock", "Z.ai GLM Coding Plan": "zai_glm", "Z.ai API": "zai_api" }[name] || name.toLowerCase().replace(/[^a-z0-9]+/g, "_"), name, sign_in: "api_key", terms: name === "Z.ai GLM Coding Plan", needs_weekly_budget: name !== "Z.ai GLM Coding Plan", popular: i + 1,
    fields: name === "Azure" ? [{ name: "api_base", label: "API Base", kind: "url", required: true, hint: "For example https://...", options: null }, { ...key, required: false, label: "Azure API Key", hint: "For example Enter your Azure API Key" },
      ...["Tenant ID", "Client ID", "API Version", "Base Model"].map((l) => ({ name: l.toLowerCase().replace(" ", "_"), label: l, kind: "text", required: false, hint: null, options: null }))] : [key] })),
  ...Array.from({ length: 80 }, (_, i) => ({ id: `provider_${i}`, name: i ? `provider_${i}` : "Cohere", sign_in: "api_key", terms: false, needs_weekly_budget: true, popular: null, fields: [key] })),
  { id: "custom_openai", name: "Custom Openai", sign_in: "api_key", terms: false, needs_weekly_budget: true, popular: null, fields: [{ name: "api_base", label: "API Base", kind: "url", required: true, hint: null, options: null }, { ...key, required: false }] },
];
/** A sign-in shared with all groups; `out`: the provider ended it. */
export const sharedLogin = (id: string, label: string, provider: string, out = false): Json => ({ id, label, provider, plan: "subscription_window", owner: null, group: null, shared: true, managed_by: "u-ben", key_end: "",
  status: out ? "needs_login" : "active", signed_out: out, renewed_at: iso(200), admin_paused: false, limit_pct: null, windows: [{ window: "5h", used_pct: 40, reset_at: later(100), known: true }, { window: "7d", used_pct: 22, reset_at: later(4000), known: true }],
  group_caps: { platform: 33.33, design: 33.33, data: 33.33 }, group_spent: {}, group_used_pct: { platform: 12, data: 4.5 } });

export function story(opts: { empty?: boolean } = {}) {
  const p = (id: string, name: string, home: string | null, extra: Json = {}) => ({ id, name, email: `${name.toLowerCase().replace(/ /g, ".").normalize("NFD").replace(/[\u0300-\u036f]/g, "")}@northwind.dev`, home, ask: [] as string[], roles: [] as string[], status: "active", ...extra });
  const s = {
    me: { user_id: "u-ben", name: "Ben Okafor", web_origin: "https://keyconnect.northwind.test" },
    groups: [
      { id: "g-platform", name: "platform", rules: structuredClone(RULES), deleted: false },
      { id: "g-design", name: "design", rules: structuredClone(RULES), deleted: false },
      { id: "g-data", name: "data", rules: { ...structuredClone(RULES), highestLimit: 70, sortKeys: ["reset", "headroom"] }, deleted: false },
    ] as Json[],
    people: [
      p("u-ben", "Ben Okafor", "g-platform", { roles: ["admin"] }),
      p("u-ana", "Ana Kovacs", "g-platform", { roles: ["group-admin"] }),
      p("u-bob", "Bob Lindqvist", "g-platform"),
      p("u-johnny", "Johnny Reyes", "g-platform"),
      p("u-kenji", "Kenji Mori", "g-design", { ask: ["g-platform"], roles: ["group-admin"] }),
      p("u-sofia", "Sofia Brandt", "g-design"),
      p("u-tomas", "Tomás Silva", "g-data"),
    ] as Json[],
    accounts: [
      { id: "a-johnny-max", label: "Claude Max", provider: "anthropic", plan: "subscription_window", owner: "u-johnny", group: "g-platform", status: "active", admin_paused: false, limit_pct: 70, windows: [{ window: "5h", used_pct: 62, reset_at: later(190), known: true }, { window: "7d", used_pct: 20, reset_at: later(3000), known: true }] },
      { id: "a-bob-pro", label: "<img src=x onerror=alert(1)>", provider: "anthropic", plan: "subscription_window", owner: "u-bob", group: "g-platform", status: "active", admin_paused: false, limit_pct: 60, windows: [{ window: "5h", used_pct: 10, reset_at: later(60), known: true }] },
      { id: "a-ana-gpt", label: "GPT Team", provider: "chatgpt", plan: "subscription_window", owner: "u-ana", group: "g-platform", status: "active", admin_paused: false, limit_pct: 60, windows: [{ window: "7d", used_pct: 30, reset_at: later(900), known: true }] },
      { id: "a-shared-deepseek", label: "Company DeepSeek key", provider: "deepseek", plan: "metered", owner: null, group: null, shared: true, key_end: "7f2c", weekly_budget_usd: 200, spent_7d_usd: 41.5, status: "active", admin_paused: false, limit_pct: null, windows: [],
        group_caps: { platform: 33.33, design: 33.33, data: 33.33 }, group_spent: { platform: 30, data: 11.5 } },
      // a group account (D24): no owner, its group, the group admin who connected it
      { id: "a-team-claude", label: "Team Claude", provider: "anthropic", plan: "subscription_window", owner: null, group: "g-platform", managed_by: "u-ana", status: "active", admin_paused: false, limit_pct: 100, windows: [{ window: "5h", used_pct: 35, reset_at: later(140), known: true }, { window: "7d", used_pct: 48, reset_at: later(5200), known: true }] },
    ] as Json[],
    gifts: [{ id: "gift-1", account: "a-johnny-max", giver: "u-johnny", receiver: "u-bob", group: "g-platform", amount: "20", unit: "pct" }] as Json[],
    keys: [
      { id: "k-1", name: "laptop", owner: "u-bob", group: "g-platform", status: "active" },
      { id: "k-2", name: "laptop", owner: "u-sofia", group: "g-design", status: "active" },
    ] as Json[],
    links: [{ id: "il-1", group: "g-platform", made_by: { user_id: "u-ana", name: "Ana Kovacs", former: false }, created_at: iso(600), expires_at: later(8000), max_uses: 10, uses: 3, status: "live" }] as Json[],
    maxDays: 7,
    shortNames: { claude: "anthropic/claude-sonnet-4-5", gpt: "openai/gpt-5", flash: "gemini/gemini-2.5-flash" } as Record<string, string>,
    modelSettings: { "openai/o3-pro": { stream_timeout: 300 } } as Record<string, Json>,
    routeSettings: { deepseek: { timeout: 300, stream_timeout: 60, headers: { "X-Egress-Token": "egress-7f2c-91aa-0b3d" } } } as Record<string, Json>,
    audit: [{ id: 2, when: iso(5), who: "Ana Kovacs", actor: "u-ana", source: "web (group admin)", action: "invite_link.revoke.refused", object: { type: "invite_link", id: "il-9" }, group: { id: "g-design", name: "design" }, outcome: "refused", before: null, after: null },
      { id: 1, when: iso(30), who: "Ana Kovacs", actor: "u-ana", source: "web (group admin)", action: "group.rules", object: { type: "group", id: "g-platform" }, group: { id: "g-platform", name: "platform" }, outcome: "done", before: { spareOrder: [{ key: "headroom", dir: "desc" }] }, after: { spareOrder: DEFAULT_ORDER } }] as Json[],
    health: [
      { id: "redis", name: "Redis", status: "issue", reason: "not reachable since 10:42", code: "unreachable", latency_ms: null, last_success: iso(20), last_failure: iso(0), correlation_id: "c0ffee12", details: [] },
      { id: "litellm", name: "LiteLLM", status: "healthy", reason: "Ready, version 1.116.0", code: "ok", latency_ms: 38, last_success: iso(0), last_failure: null, correlation_id: null, details: [] },
      { id: "postgres", name: "Postgres", status: "healthy", reason: "Answering", code: "ok", latency_ms: 3, last_success: iso(0), last_failure: null, correlation_id: null, details: [] },
      { id: "refused-edits", name: "Edits refused on LiteLLM's pages", status: "issue", reason: "1 edit refused in the last 24 hours", code: "drift", details: [{ when: iso(60), who: "Sofia Brandt", method: "POST", path: "/key/update" }] },
    ] as Json[],
    noModels: false, oneModel: false, noRequests: false, // a new server: no account serves a model, nobody asked yet
    logins: {} as Record<string, Json>,
    appFinishes: false, // the desktop app catches the callback of a sign-in without a device code
    calls: [] as { method: string; path: string; body: any }[],
    authCalls: 0,
  };
  if (opts.empty) {
    s.groups = []; s.accounts = []; s.gifts = []; s.keys = []; s.links = []; s.audit = [];
    s.people = [p("u-ben", "Ben Okafor", null, { roles: ["admin"] })];
  }
  return s;
}
export type Story = ReturnType<typeof story>;

const lifetimesFor = (max: number) => [["1h", 0], ["1d", 1], ["7d", 7], ["14d", 14], ["30d", 30]].filter(([, d]) => (d as number) <= max).map(([l]) => l);
const err = (status: number, message: string, extra: Json = {}) => ({ status, body: { error: { type: "keyconnect_x", message, code: status, ...extra } } });

export function api(s: Story, method: string, path: string, body: any): { status?: number; body: any } {
  const live = () => s.groups.filter((g) => !g.deleted);
  const g = (id: string) => live().find((x) => x.id === id);
  const name = (uid: string) => s.people.find((x) => x.id === uid)?.name || uid;
  const gname = (id: string) => s.groups.find((x) => x.id === id)?.name || "";
  const tokenOf = (x: Json) => JSON.stringify(x.rules) + x.name;
  const m = (rx: RegExp) => path.match(rx);
  let r: RegExpMatchArray | null;
  if (method !== "GET") s.calls.push({ method, path, body });
  if (path === "/plugin-auth") { s.authCalls++; return { body: { ...s.me, csrf: "csrf-1" } }; }
  if (path === "/me") return { body: s.me };
  if (path === "/groups" && method === "GET") return { body: live().map((x) => ({ id: x.id, name: x.name, members: s.people.filter((q) => q.home === x.id).length, ask_only: s.people.filter((q) => q.ask.includes(x.id)).length, admins: s.people.filter((q) => q.home === x.id && q.roles.includes("group-admin")).map((q) => q.id), rules: x.rules, token: tokenOf(x), order_is_default: JSON.stringify(x.rules.spareOrder) === JSON.stringify(DEFAULT_ORDER) })) };
  if (path === "/groups" && method === "POST") {
    if (live().some((x) => x.name === body.name)) return err(409, `A group named ${body.name} already exists`);
    const id = `g-${body.name}`; s.groups.push({ id, name: body.name, rules: structuredClone(RULES), deleted: false });
    if (body.make_home) s.people.find((q) => q.id === s.me.user_id)!.home = id;
    return { body: { id, name: body.name } };
  }
  if ((r = m(/^\/groups\/([^/]+)$/)) && method === "PATCH") { g(r[1])!.name = body.name; return { body: { id: r[1], name: body.name } }; }
  if ((r = m(/^\/groups\/([^/]+)$/)) && method === "DELETE") { g(r[1])!.deleted = true; s.people.forEach((q) => { if (q.home === r![1]) q.home = null; }); return { body: { ok: true } }; }
  if ((r = m(/^\/groups\/([^/]+)\/impact$/))) return { body: { members: s.people.filter((q) => q.home === r![1]).length, ask_only: 0, accounts: s.accounts.filter((a) => a.group === r![1]).length } };
  if ((r = m(/^\/groups\/([^/]+)\/rules\/preview$/))) {
    const clamps = s.accounts.filter((a) => a.group === r![1] && a.limit_pct > body.rules.highestLimit).map((a) => `${name(a.owner)}'s ${a.label} limit ${a.limit_pct}% to ${body.rules.highestLimit}%`);
    return { body: { clamps } };
  }
  if ((r = m(/^\/groups\/([^/]+)\/rules$/))) {
    const x = g(r[1])!;
    if (body.token !== tokenOf(x)) return err(409, "Changed by someone else, reload");
    if (body.rules.highestLimit % 5) return err(400, "Use a multiple of 5 between 10 and 100");
    x.rules = body.rules; s.accounts.filter((a) => a.group === x.id).forEach((a) => { a.limit_pct = Math.min(a.limit_pct, body.rules.highestLimit); });
    return { body: { rules: x.rules, token: tokenOf(x) } };
  }
  if ((r = m(/^\/groups\/([^/]+)\/order\/reset$/))) { const x = g(r[1])!; x.rules.spareOrder = DEFAULT_ORDER; return { body: { rules: x.rules, token: tokenOf(x) } }; }
  if ((r = m(/^\/groups\/([^/]+)\/admins$/))) {
    const q = s.people.find((x) => x.id === body.user_id)!;
    if (q.home !== r[1]) return err(409, `${q.name}'s home group is ${gname(q.home)}`);
    q.roles.push("group-admin"); return { body: { ok: true } };
  }
  if ((r = m(/^\/groups\/([^/]+)\/admins\/([^/]+)$/))) { const q = s.people.find((x) => x.id === r![2])!; q.roles = q.roles.filter((x: string) => x !== "group-admin"); return { body: { ok: true } }; }
  if ((r = m(/^\/groups\/([^/]+)\/links$/)) && method === "GET") return { body: s.links.filter((l) => l.group === r![1]) };
  if ((r = m(/^\/groups\/([^/]+)\/links$/)) && method === "POST") {
    if (!lifetimesFor(s.maxDays).includes(body.lifetime)) return err(422, "Above the realm maximum");
    const id = `il-${s.links.length + 2}`;
    s.links.push({ id, group: r[1], made_by: { user_id: s.me.user_id, name: s.me.name, former: false }, created_at: iso(), expires_at: later(10000), max_uses: body.max_uses, uses: 0, status: "live" });
    return { body: { id, url: "https://keyconnect.northwind.test/join/Hq4mZt8VnR0kXa7cL2wP5eJy" } };
  }
  if ((r = m(/^\/links\/([^/]+)$/))) { const l = s.links.find((x) => x.id === r![1]); if (!l) return err(404, "Invite link not found"); l.status = "revoked"; return { body: { ok: true } }; }
  if (path === "/invite-link-max" && method === "GET") return { body: { days: s.maxDays, lifetimes: lifetimesFor(s.maxDays) } };
  if (path === "/invite-link-max") { s.maxDays = body.days; return { body: { days: s.maxDays, lifetimes: lifetimesFor(s.maxDays) } }; }
  const personOut = (q: Json) => ({ id: q.id, name: q.name, email: q.email, home: q.home ? { id: q.home, name: gname(q.home) } : null, ask_only: q.ask.map((a: string) => ({ id: a, name: gname(a) })), roles: q.roles, can_reset_sign_in: !q.roles.includes("admin"), status: q.status });
  if (path === "/people" && method === "GET") return { body: s.people.filter((q) => q.home || q.ask.length || q.roles.includes("admin")).map((q) => ({ ...personOut(q), keys: s.keys.filter((k) => k.owner === q.id && k.status !== "revoked").length, accounts: s.accounts.filter((a) => a.owner === q.id).length })) };
  if (path === "/people" && method === "POST") {
    if (s.people.some((q) => q.email === body.email)) return err(409, "Someone with this email is already in KeyConnect.");
    const id = `u-new${s.people.length}`;
    s.people.push({ id, name: body.name, email: body.email, home: body.home_group_id, ask: [], roles: body.group_admin ? ["group-admin"] : [], status: "active" });
    return { body: { user_id: id, temporary_password: "Tq7mZr4KxPa2Wn9e", mailed: false } };
  }
  if ((r = m(/^\/people\/([^/]+)$/))) {
    const q = s.people.find((x) => x.id === r![1])!;
    return { body: { ...personOut(q), keys: s.keys.filter((k) => k.owner === q.id && k.status !== "revoked").map((k) => ({ id: k.id, name: k.name, prefix: "sk-kc-Ab", status: k.status, last_used_at: iso(2) })),
      accounts: s.accounts.filter((a) => a.owner === q.id).map((a) => ({ id: a.id, label: a.label, provider: a.provider, status: a.admin_paused ? "paused" : a.status })), gifts: [] } };
  }
  if ((r = m(/^\/people\/([^/]+)\/impact$/))) return { body: { gifts: 0, keys: s.keys.filter((k) => k.owner === r![1]).length, accounts: s.accounts.filter((a) => a.owner === r![1]).map((a) => a.label), group: "x" } };
  const who = (r = m(/^\/people\/([^/]+)\//)) ? s.people.find((x) => x.id === r![1])! : null;
  if (who && path.endsWith("/home")) { who.home = body.group_id; who.ask = who.ask.filter((a: string) => a !== body.group_id); who.roles = who.roles.filter((x: string) => x !== "group-admin"); return { body: { ok: true } }; }
  if (who && path.endsWith("/ask") && method === "POST") { who.ask.push(body.group_id); return { body: { ok: true } }; }
  if (who && (r = m(/\/ask\/([^/]+)$/))) { who.ask = who.ask.filter((a: string) => a !== r![1]); return { body: { ok: true } }; }
  if (who && path.endsWith("/roles") && method === "POST") { who.roles.push(body.role); return { body: { ok: true } }; }
  if (who && (r = m(/\/roles\/([^/]+)$/))) { who.roles = who.roles.filter((x: string) => x !== r![1]); return { body: { ok: true } }; }
  if (who && path.endsWith("/suspend")) { who.status = "suspended"; return { body: { ok: true } }; }
  if (who && path.endsWith("/restore")) { who.status = "active"; return { body: { ok: true } }; }
  if (who && path.endsWith("/revoke-keys")) { const ks = s.keys.filter((k) => k.owner === who.id && k.status !== "revoked"); ks.forEach((k) => { k.status = "revoked"; }); return { body: { revoked: ks.length } }; }
  if (who && path.endsWith("/pause-accounts")) { const as = s.accounts.filter((a) => a.owner === who.id && !a.admin_paused); as.forEach((a) => { a.admin_paused = true; }); return { body: { paused: as.length } }; }
  if (who && path.endsWith("/remove-passkeys")) return { body: { ok: true, mailed: false } };
  if (who && path.endsWith("/temporary-password")) {
    if (who.roles.includes("admin")) return err(403, "An admin's password is reset on the server (see the deploy guide)");
    return { body: { temporary_password: "Hc3vNq8LmRt5Ys2k", mailed: false } };
  }
  if (path === "/accounts") {
    const provs = [...new Set(s.accounts.map((a) => a.provider))];
    const pname: Record<string, string> = Object.fromEntries(CATALOGUE.map((c) => [c.id, c.name]));
    return { body: { accounts: s.accounts.map((a) => ({ id: a.id, label: a.label, provider: a.provider, provider_name: pname[a.provider], family: a.provider, plan: a.plan, status: a.admin_paused ? "paused" : a.status, sharing_enabled: true, limit_pct: a.limit_pct, windows: a.windows,
      tier: "", owner: a.owner ? { user_id: a.owner, name: name(a.owner) } : null, group: a.group ? { id: a.group, name: gname(a.group) } : null, shared: !!a.shared, managed_by: a.managed_by ? { user_id: a.managed_by, name: name(a.managed_by) } : null, admin_paused: a.admin_paused, needs_attention: a.admin_paused, weekly_budget_usd: a.weekly_budget_usd ?? null, spent_7d_usd: a.spent_7d_usd ?? 0, models: [],
      ...(a.shared ? { key_end: a.key_end, group_caps: a.group_caps, group_spent: a.group_spent, ...(a.group_used_pct && { group_used_pct: a.group_used_pct, renewed_at: a.renewed_at, signed_out: a.signed_out }) } : {}) })),
      providers: provs.map((pr) => { const as = s.accounts.filter((a) => a.provider === pr); return { id: pr, name: pname[pr], accounts: as.length, attention: as.filter((a) => a.admin_paused).length, paused: as.every((a) => a.admin_paused), requests_1h: 40, error_rate_1h: 0.002, slow_1h: 1 }; }) } };
  }
  if (path === "/accounts/shared" && method === "POST") { // D18: API keys only, checked with one call
    const label = String(body.label ?? "").trim() || `${CATALOGUE.find((c) => c.id === body.provider)!.name} (shared)`;
    if (label.length > 40) return err(400, "Enter a name of 1 to 40 characters.");
    const dup = s.accounts.find((a) => a.shared && a.label.toLowerCase() === label.toLowerCase());
    if (dup) return err(409, `You already have an account named '${dup.label}'.`);
    if (!/^(sk|gsk)-/.test(String(body.api_key))) return err(400, "This doesn't look like a key for this provider.");
    const even = Math.round(10000 / live().length) / 100, cap = body.group_cap_pct ?? even;
    s.accounts.push({ id: `a-shared-${s.accounts.length}`, label, provider: body.provider, plan: "metered", owner: null, group: null, shared: true, key_end: String(body.api_key).slice(-4), weekly_budget_usd: body.weekly_budget_usd, spent_7d_usd: 0, status: "active", admin_paused: false, limit_pct: null, windows: [],
      group_caps: Object.fromEntries(live().map((x) => [x.name, cap])), group_spent: {} });
    return { status: 201, body: { id: s.accounts.at(-1)!.id } };
  }
  if (path === "/providers/catalogue") return { body: CATALOGUE };
  // sign-ins shared with all groups (D30): a device code, or the address of the last page
  const started = (provider: string, extra: Json) => {
    const id = `login-${Object.keys(s.logins).length + 1}`, device = CATALOGUE.find((c) => c.id === provider)!.sign_in === "device";
    s.logins[id] = { provider, polls: 0, ...extra };
    return { status: 201, body: { login_id: id, kind: device ? "device" : "paste", authorize_url: device ? null : "https://claude.ai/oauth/authorize?state=x", app_url: device ? null : `keyconnect://signin?server=https%3A%2F%2Fkc.example.com&login=${id}`, verification_uri: device ? "https://auth.openai.com/device" : null, user_code: device ? "KQ7M-4TZP" : null, interval_s: 1, expires_in_s: 600 } };
  };
  const finish = (l: Json) => {
    if (l.account) { const a = s.accounts.find((x) => x.id === l.account)!; Object.assign(a, { status: "active", signed_out: false, renewed_at: iso(0) }); return { body: { status: "done", account_id: a.id, message: null } }; }
    const cap = l.cap ?? Math.round(10000 / live().length) / 100, a = sharedLogin(`a-shared-${s.accounts.length}`, l.label, l.provider);
    s.accounts.push({ ...a, group_caps: Object.fromEntries(live().map((x) => [x.name, cap])), group_used_pct: {}, renewed_at: iso(0) });
    return { body: { status: "done", account_id: a.id, message: null } };
  };
  if (path === "/accounts/shared/logins" && method === "POST") {
    if (!body.terms_confirmed) return err(400, "Confirm the provider-terms warning first.");
    const label = String(body.label ?? "").trim() || `${CATALOGUE.find((c) => c.id === body.provider)!.name} (shared)`;
    const dup = s.accounts.find((a) => a.shared && a.label.toLowerCase() === label.toLowerCase());
    if (dup) return err(409, `You already have an account named '${dup.label}'.`);
    return started(body.provider, { label, cap: body.group_cap_pct });
  }
  if ((r = m(/^\/accounts\/([^/]+)\/relogin$/))) return started(s.accounts.find((a) => a.id === r![1])!.provider, { account: r[1] });
  if ((r = m(/^\/accounts\/shared\/logins\/([^/]+)\/redirect$/))) return body.redirect_url.includes("code=") ? finish(s.logins[r[1]]) : err(400, "This redirect does not belong to this sign-in.");
  if ((r = m(/^\/accounts\/shared\/logins\/([^/]+)$/)) && method === "GET") { const l = s.logins[r[1]]; const own = CATALOGUE.find((c) => c.id === l.provider)!.sign_in === "device" || s.appFinishes; return !own || ++l.polls < 2 ? { body: { status: "pending", account_id: null, message: null } } : finish(l); }
  if ((r = m(/^\/accounts\/shared\/logins\/([^/]+)$/)) && method === "DELETE") return { status: 204, body: null };
  if ((r = m(/^\/accounts\/([^/]+)\/caps$/))) {
    const a = s.accounts.find((x) => x.id === r![1])!, even = Math.round(10000 / live().length) / 100;
    for (const [id, v] of Object.entries<number | null>(body.caps)) { if (v != null && !Number.isInteger(v)) return err(400, "Use a whole percent from 0 to 100."); if (id !== "*") a.group_caps[gname(id)] = v ?? even; }
    s.audit.unshift({ id: 9, when: iso(0), who: "Ben Okafor", actor: "u-ben", source: "LiteLLM plugin", action: "account.shared_caps", object: { type: "account", id: a.id }, group: null, outcome: "done", before: { caps: {} }, after: { caps: { "g-platform": 50 } } });
    return { body: { caps: body.caps } };
  }
  if ((r = m(/^\/accounts\/([^/]+)$/)) && method === "DELETE") { // group and shared accounts; personal 404
    const a = s.accounts.find((x) => x.id === r![1] && !x.owner);
    if (!a) return err(404, "Account not found");
    s.accounts = s.accounts.filter((x) => x !== a); return { status: 204, body: null };
  }
  if ((r = m(/^\/accounts\/([^/]+)\/(pause|resume)$/))) { s.accounts.find((a) => a.id === r![1])!.admin_paused = r[2] === "pause"; return { body: { ok: true } }; }
  if ((r = m(/^\/providers\/([^/]+)\/(pause|resume)$/))) { const as = s.accounts.filter((a) => a.provider === r![1]); as.forEach((a) => { a.admin_paused = r![2] === "pause"; }); return { body: { paused: as.length, resumed: as.length } }; }
  if (path === "/gifts") return { body: s.gifts.map((x) => ({ id: x.id, account: { id: x.account, label: s.accounts.find((a) => a.id === x.account)?.label, provider: "anthropic" }, giver: { user_id: x.giver, name: name(x.giver) }, receiver: { user_id: x.receiver, name: name(x.receiver) }, group: { id: x.group, name: gname(x.group) }, amount: x.amount, unit: x.unit, status: "active", approved_at: iso(3000), ends_at: null })) };
  if ((r = m(/^\/gifts\/([^/]+)\/end$/))) { s.gifts = s.gifts.filter((x) => x.id !== r![1]); return { body: { ok: true } }; }
  if (path === "/keys") return { body: s.keys.filter((k) => k.status !== "revoked").map((k) => ({ id: k.id, name: k.name, prefix: "sk-kc-Ab", status: k.status, last_used_at: iso(2), owner: { user_id: k.owner, name: name(k.owner) }, group: { id: k.group, name: gname(k.group) }, created_at: iso(9000) })) };
  if ((r = m(/^\/keys\/([^/]+)\/revoke$/))) { s.keys.find((k) => k.id === r![1])!.status = "revoked"; return { body: { ok: true } }; }
  if (path === "/models" && method === "GET" && s.noModels) return { body: { models: [], makers: {}, routes: {}, short_names: [], model_settings: {}, gateway: GATEWAY, source: null } };
  if (path === "/models" && method === "GET") {
    const short = (id: string) => Object.entries(s.shortNames).filter(([, t]) => t === id).map(([n]) => n);
    const routes = Object.fromEntries(Object.entries(CATALOG.routes).map(([id, r]) => {
      const st = s.routeSettings[id] || {};
      return [id, { ...r, settings: { ...(st.timeout != null && { timeout: st.timeout }), ...(st.stream_timeout != null && { stream_timeout: st.stream_timeout }), headers: Object.keys(st.headers || {}).sort() } }];
    }));
    return { body: { models: (s.oneModel ? CATALOG.models.slice(0, 1) : CATALOG.models).map((x) => ({ ...x, short: short(x.id) })), makers: CATALOG.makers, routes, short_names: Object.entries(s.shortNames).map(([n, t]) => ({ name: n, target: t })),
      model_settings: s.modelSettings, gateway: GATEWAY, source: s.oneModel ? null : { name: "models.dev", updated_at: iso(40) } } };
  }
  const sorted = (o: Json) => JSON.stringify(Object.keys(o).sort().map((k) => [k, o[k]]));
  const changed = (was: Json | undefined, now: Json) => !!was && sorted(was) !== sorted(now);
  const bounds = (b: Json) => {
    for (const [f, lo] of [["timeout", 30], ["stream_timeout", 10]] as const) {
      if (b[f] != null && b[f] < lo) return err(400, `At least ${lo} s.`, { field: f });
      if (b[f] != null && b[f] > 600) return err(400, "At most 600 s.", { field: f });
    }
    if (b.stream_timeout != null && b.stream_timeout > (b.timeout ?? GATEWAY.timeout)) return err(400, "At most the whole-answer timeout.", { field: "stream_timeout" });
    return null;
  };
  if ((r = m(/^\/model-settings\/(.+)$/))) {
    const id = decodeURIComponent(r[1]);
    if (changed(body?.was, s.modelSettings[id] || {})) return err(409, "Changed by someone else, reload");
    if (method === "DELETE") { delete s.modelSettings[id]; return { body: { ok: true } }; }
    const bad = bounds(body); if (bad) return bad;
    s.modelSettings[id] = Object.fromEntries(Object.entries(body).filter(([k, v]) => k !== "was" && v != null)); return { body: s.modelSettings[id] };
  }
  if ((r = m(/^\/route-settings\/([^/]+)$/))) {
    const id = r[1], route = CATALOG.routes[id];
    if (!route) return err(404, "No such route");
    const { headers: had = {}, ...times } = s.routeSettings[id] || {};
    if (changed(body?.was, { ...times, headers: Object.keys(had).sort() })) return err(409, "Changed by someone else, reload");
    if (method === "DELETE") { delete s.routeSettings[id]; return { body: { ok: true } }; }
    const bad = bounds(body); if (bad) return bad;
    const old = s.routeSettings[id]?.headers || {}, headers: Record<string, string> = {};
    for (const [n, v] of Object.entries<string | null>(body.headers || {})) {
      const low = n.toLowerCase();
      if (!route.headers_allowed) return err(400, "Subscription sign-ins send only what the provider's own app sends.", { field: "headers" });
      if (!/^[!#$%&'*+.^_`|~0-9A-Za-z-]{1,64}$/.test(n)) return err(400, "Use letters, digits and dashes, up to 64.", { field: "headers" });
      if (KEY_HEADERS.includes(low)) return err(400, "KeyConnect sets the key. This header can't be added.", { field: "headers" });
      if (OUR_HEADERS.includes(low) || OUR_PREFIXES.some((x) => low.startsWith(x))) return err(400, "KeyConnect or LiteLLM sets this header.", { field: "headers" });
      if (v == null && !(n in old)) return err(400, "Enter a value.", { field: "headers" });
      headers[n] = v ?? old[n];
    }
    s.routeSettings[id] = { ...(body.timeout != null && { timeout: body.timeout }), ...(body.stream_timeout != null && { stream_timeout: body.stream_timeout }), headers };
    return { body: { ...s.routeSettings[id], headers: Object.keys(headers).sort() } };
  }
  if ((r = m(/^\/short-names\/([^/]+)$/)) && method === "PUT") {
    const old = s.shortNames[r[1]];
    if (old && old.split("/")[0] !== body.target.split("/")[0]) return err(400, "A short name can't switch provider.");
    if (!CATALOG.models.some((x) => x.id === body.target)) return err(400, `No account serves ${body.target}.`);
    s.shortNames[r[1]] = body.target; return { body: { name: r[1], target: body.target } };
  }
  if ((r = m(/^\/short-names\/([^/]+)$/))) { delete s.shortNames[decodeURIComponent(r[1])]; return { body: { ok: true } }; }
  if (path === "/requests" && s.noRequests) return { body: { counts: { moved: 0, refused: 0, lost: 0 }, rows: [] } };
  if (path === "/requests") return { body: { counts: { moved: 1, refused: 1, lost: 0 }, rows: [
    { id: "r1", when: iso(50), user: { user_id: "u-bob", name: "Bob Lindqvist" }, group: { id: "g-platform", name: "platform" }, model: "anthropic/claude-sonnet-4-5", kind: "refused", what: "Refused: every Claude account at its limit for others", account: null, http_status: 429 },
    { id: "r2", when: iso(90), user: { user_id: "u-sofia", name: "Sofia Brandt" }, group: { id: "g-design", name: "design" }, model: "anthropic/claude-sonnet-4-5", kind: "moved", what: "Moved to another account, thinking kept", account: "Claude Max", http_status: 200 }] } };
  if (path === "/health") return { body: { checks: s.health } };
  if (path.startsWith("/audit")) return { body: { rows: s.audit } };
  return err(404, `fake: no route ${method} ${path}`);
}

/** Serve the built plugin and the fake API on ORIGIN. Returns the story for assertions. */
export async function fakePlugin(page: Page, s: Story = story()) {
  if (!existsSync(join(DIST, "plugin.html"))) throw new Error("build the plugin first: npm run build --prefix server/web");
  await page.route(`${ORIGIN}/**`, async (route: Route) => {
    const url = new URL(route.request().url());
    if (url.pathname.startsWith("/kc-plugin/api/")) {
      const req = route.request();
      const body = req.postData() ? JSON.parse(req.postData()!) : undefined;
      const out = api(s, req.method(), url.pathname.slice("/kc-plugin/api".length), body);
      return route.fulfill({ status: out.status || 200, contentType: "application/json", body: out.status === 204 ? "" : JSON.stringify(out.body) });
    }
    if (url.pathname.startsWith("/kc-plugin")) {
      const rel = normalize(url.pathname.replace(/^\/kc-plugin\/?/, "") || "plugin.html");
      const file = join(DIST, rel);
      if (!file.startsWith(DIST) || !existsSync(file)) return route.fulfill({ status: 404, body: "" });
      return route.fulfill({ status: 200, contentType: TYPES[extname(file)] || "application/octet-stream", body: readFileSync(file), headers: { "content-security-policy": CSP } });
    }
    if (url.pathname === "/frame.html") { // a stand-in for LiteLLM: frames the plugin and posts the claim
      return route.fulfill({ status: 200, contentType: "text/html", body: '<!doctype html><html><body><iframe id="f" src="/kc-plugin/" title="KeyConnect" style="width:1200px;height:800px"></iframe><script>document.getElementById("f").addEventListener("load", e => e.target.contentWindow.postMessage({type: "litellm-auth", session_claim: "claim-1"}, location.origin));</script></body></html>' });
    }
    return route.fulfill({ status: 404, body: "" });
  });
  return s;
}

export const openPlugin = (page: Page, tab = "groups") => page.goto(`${ORIGIN}/kc-plugin/?standalone#${tab}`);
