// Plugin data: everything the pages show, loaded from /kc-plugin/api and kept in the shapes the approved mock's
// pages read (mockups/admin-surfaces/js/data.js, plugin-data.js), so the page code stays the reviewed code. Groups are
// keyed by name in these shapes (as in the mock); `gid(name)` gives the id the API wants. `load()` refreshes it all.
import { count } from "../lib/format.js";
import { api } from "./api.js";
import { KEY_INFO, orderSentence } from "./views.js";

export const ME = { id: null, name: "", web: "" };
export const GROUPS = [];
export const PEOPLE = [];
export const ACCOUNTS = [];
export const PROVIDERS = {};
export const PROVIDER_STATE = {};
export const PROVIDER_STATS = {};
export const RULES = {};
export const TOKENS = {};
export const DEFAULT_ORDERED = {};
export const AUDIT = [];
export const KEYS = [];
export const GIFTS = [];
export const MODELS_ALL = [];
export const MAKERS = {};
export const ROUTES = {};
export const MODEL_SETTINGS = {};
export const ROUTE_SETTINGS = {};
export const GATEWAY = { timeout: 600, streamTimeout: 120 };
export const ALIASES = [];
export const COST_MAP = { source: "", version: "", models: 0 };
export const CHECKS = [];
export const REFUSED = [];
export const VERSIONS = [];
export const ROUTER_SETTINGS = [];
export const REQUESTS = [];
export const REQUEST_COUNTS = { moved: 0, refused: 0, lost: 0 };
export const INVITE_LINKS = [];
export const INVITE = { maxDays: 7, lifetimes: ["1h", "1d", "7d"] };
export const REALM_DEFAULT_ORDER = [{ key: "reset", dir: "asc" }, { key: "headroom", dir: "desc" }];

const SHARED = { id: null, name: "Shared with all groups", email: "", home: "all", askOnly: [], roles: [] };
const UNKNOWN = (id) => ({ id, name: id || "Someone", email: "", home: null, askOnly: [], roles: [] });
export const person = (id) => (id == null ? SHARED : PEOPLE.find((p) => p.id === id) || UNKNOWN(id));
export const gid = (name) => GROUPS.find((g) => g.name === name)?.id;
const gname = (id) => GROUPS.find((g) => g.id === id)?.name || "";

const WINDOW_NAME = { "5h": "5-hour", "1d": "Daily", "7d": "Weekly", "1mo": "Monthly" };
const LIFETIME = { "1h": ["1h", "1 hour"], "1d": ["1", "1 day"], "7d": ["7", "7 days"], "14d": ["14", "14 days"], "30d": ["30", "30 days"] };
export const lifetimeOf = (v) => Object.entries(LIFETIME).find(([, [x]]) => x === v)?.[0] || "7d";
export const inviteDays = () => INVITE.lifetimes.map((l) => LIFETIME[l]).filter(Boolean);
export const INVITE_USES = [["1", "1 person"], ["5", "5 people"], ["10", "10 people"], ["25", "25 people"], ["50", "50 people"], ["", "No limit"]];

const minsUntil = (iso) => (iso ? Math.max(0, (Date.parse(iso) - Date.now()) / 60000) : null);
const replace = (arr, items) => { arr.splice(0, arr.length, ...items); };
const assign = (obj, value) => { for (const k of Object.keys(obj)) delete obj[k]; Object.assign(obj, value); };

/** "Today 09:58", "Mon 17:02" within a week, else "Nov 28". */
export function when(iso) {
  if (!iso) return "";
  const d = new Date(iso), now = new Date();
  const hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  if (d.toDateString() === now.toDateString()) return `Today ${hm}`;
  if (Math.abs(now - d) < 6 * 86400000) return `${d.toLocaleDateString("en", { weekday: "short" })} ${hm}`;
  return d.toLocaleDateString("en", { month: "short", day: "numeric" });
}

/** In-a-sentence expiry of an invite link: "in 6 days", "expired Dec 5". */
function expiry(iso, status) {
  if (status === "revoked") return "revoked";
  const m = minsUntil(iso);
  if (!m) return `expired ${when(iso)}`;
  if (m < 120) return `in ${count(Math.round(m), "minute")}`;
  if (m < 2880) return `in ${Math.round(m / 60)} hours`;
  return `in ${Math.round(m / 1440)} days`;
}

// ---------------------------------------------------------------- audit rows in words
const ACTION_WORDS = {
  "group.create": "Group created", "group.rename": "Group renamed", "group.delete": "Group deleted",
  "group.rules": "Sharing rules changed", "membership.home": "Home group changed",
  "membership.ask_only.add": "Ask-only group added", "membership.ask_only.remove": "Ask-only group removed",
  "membership.group_deleted": "Left with a deleted group", "role.grant": "Role granted", "role.remove": "Role removed",
  "user.suspend": "Person suspended", "user.restore": "Person restored", "user.add": "Person added",
  "user.temporary_password": "Temporary password set", "user.passkeys_removed": "Passkeys removed", "account.admin_disable": "Account paused",
  "account.admin_enable": "Account resumed", "provider.pause": "Provider paused", "provider.resume": "Provider resumed",
  "account.connect": "Account connected", "account.relogin": "Signed in again", "account.shared_caps": "Shared caps changed",
  "account.disconnect": "Account disconnected",
  "gift.end": "Gift ended", "key.revoke": "Key revoked", "keys.revoke_all": "All keys revoked",
  "short_name.set": "Short name set", "short_name.remove": "Short name removed",
  "gate.refused": "Edit refused on LiteLLM's pages", "sharing.clamp": "Limit lowered by new bounds",
  "invite_link.create": "Invite link created", "invite_link.revoke": "Invite link revoked",
  "invite_links.max_days": "Invite link maximum changed",
};
export const actionWords = (a) => ACTION_WORDS[a] || (a.charAt(0).toUpperCase() + a.slice(1)).replace(/[._]/g, " ").replace(/ refused$/, "");
const KEY_WORDS = {
  highestLimit: "share of one account", defaultLimit: "default limit for new accounts", biggestGift: "one gift",
  leftoverMargin: "reserve when sharing leftovers", askExpiryDays: "unanswered asks end after", providerHighestLimit: "share of a provider's account",
  sortKeys: "sorting the group admin may use:", spareOrder: "whose tokens are used first:", spareMovable: "members may use shared tokens before their own:",
  timeout: "whole answer", stream_timeout: "first byte", target: "points to", group_admin_of: "group admin of", max_uses: "people at most", home_group: "home group", status: "status", name: "name",
  limit_pct: "limit", admin_disabled: "paused by an admin", role: "role", ask_groups: "can ask in",
  account_id: "account", giver: "from", receiver: "to", expires_at: "works until", ends_at: "ends",
};
/** A stored id as the name we have for it, a stored time as the usual date text. */
const named = (v) => PEOPLE.find((p) => p.id === v)?.name || gname(v) || ACCOUNTS.find((a) => a.id === v)?.name
  || (/^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(v) ? when(v) : String(v));
const show = (k, v) => {
  if (v == null) return "";
  if (k === "home_group" || k === "group_admin_of") return gname(v) || String(v);
  if (k === "ask_groups" && Array.isArray(v)) return v.map(gname).join(", ");
  if (k === "spareOrder" && Array.isArray(v) && v.length) return orderSentence(v);
  if (k === "sortKeys" && Array.isArray(v)) return v.map((x) => KEY_INFO[x]?.label.toLowerCase() || x).join(", ");
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (k === "askExpiryDays") return count(v, "day");
  if (k === "timeout" || k === "stream_timeout") return `${v} s`;
  if (["highestLimit", "defaultLimit", "biggestGift", "leftoverMargin", "limit_pct"].includes(k)) return `${v}%`;
  if (k === "caps") return Object.entries(v).map(([g, pct]) => `${g === "*" ? "every group" : gname(g) || "a deleted group"} ${pct}%`).join(", ") || "an even split";
  if (typeof v === "object") return Array.isArray(v) ? v.map(named).join(", ") : Object.entries(v).map(([a, b]) => `${named(a)} ${show(a, b)}`).join(", ");
  return named(v);
};
function change(before, after) {
  if (!before && !after) return ["", ""];
  const keys = [...new Set([...Object.keys(before || {}), ...Object.keys(after || {})])]
    .filter((k) => JSON.stringify((before || {})[k]) !== JSON.stringify((after || {})[k]) && !["outcome", "email", "gift_id"].includes(k));
  const side = (o) => keys.filter((k) => o && o[k] != null).map((k) => `${KEY_WORDS[k] || k.replaceAll("_", " ")} ${show(k, o[k])}`.trim()).join("; ");
  return [side(before), side(after)];
}
function subject(r) {
  const o = r.object || {};
  if (o.type === "user") return person(o.id).name;
  if (o.type === "group") return gname(o.id) || r.group?.name || "";
  if (o.type === "account") return ACCOUNTS.find((a) => a.id === o.id)?.name || "an account";
  if (o.type === "provider") return PROVIDERS[o.id]?.name || o.id;
  if (o.type === "key") return "API key";
  if (o.type === "short_name") return o.id;
  if (o.type === "gift") { const g = r.after || r.before || {}; return g.giver ? `${named(g.giver)} → ${named(g.receiver)}` : "a gift"; }
  if (o.type === "invite_link") return "Invite link";
  if (r.action === "gate.refused") return `${r.after?.method || ""} ${r.after?.path || ""}`.trim();
  return o.id || "";
}
const auditRow = (r) => {
  const [b, a] = change(r.before, r.after);
  return { id: r.id, at: Date.parse(r.when), t: when(r.when), actor: r.who, source: r.source, group: r.group?.name || "realm",
    action: actionWords(r.action), subject: subject(r), before: b, after: a, outcome: r.outcome };
};

// ---------------------------------------------------------------- loaders
async function loadGroups() {
  const rows = await api.groups();
  replace(GROUPS, rows.map((g) => ({ id: g.id, name: g.name, members: g.members, askOnly: g.ask_only, admins: g.admins })));
  assign(RULES, Object.fromEntries(rows.map((g) => [g.name, { ...g.rules, spareOrder: g.order_is_default ? null : g.rules.spareOrder }])));
  assign(TOKENS, Object.fromEntries(rows.map((g) => [g.name, g.token])));
  const links = (await Promise.all(rows.map((g) => api.links(g.id).then((ls) => ls.map((l) => ({ ...l, group: g.name }))).catch(() => [])))).flat();
  replace(INVITE_LINKS, links.map((l) => ({ id: l.id, group: l.group, by: l.made_by?.user_id, byName: l.made_by?.name || "",
    created: when(l.created_at), expires: expiry(l.expires_at, l.status), uses: l.uses, max: l.max_uses, status: l.status === "live" ? "live" : l.status })));
  try {
    const m = await api.inviteMax();
    Object.assign(INVITE, { maxDays: m.days, lifetimes: m.lifetimes });
  } catch { /* stream A's links not deployed: keep the default */ }
}

async function loadPeople() {
  const rows = await api.people();
  replace(PEOPLE, rows.map((p) => ({ id: p.id, name: p.name, email: p.email, emailVerified: p.email_verified !== false, home: p.home?.name || null,
    askOnly: p.ask_only.map((g) => g.name), roles: p.roles, canReset: p.can_reset_sign_in !== false, suspended: p.status === "suspended", keys: p.keys, accounts: p.accounts })));
}

async function loadAccounts() {
  const [res, gifts] = await Promise.all([api.accounts(), api.gifts()]);
  assign(PROVIDERS, Object.fromEntries(res.providers.map((p) => [p.id, { name: p.name || p.id, short: (p.name || p.id).slice(0, 2) }])));
  assign(PROVIDER_STATE, Object.fromEntries(res.providers.map((p) => [p.id, { paused: p.paused }])));
  assign(PROVIDER_STATS, Object.fromEntries(res.providers.map((p) => [p.id, p])));
  replace(GIFTS, gifts);
  replace(ACCOUNTS, res.accounts.map((a) => ({
    id: a.id, name: a.label, provider: a.provider, plan: a.plan, tier: a.tier || a.provider_name, owner: a.owner?.user_id ?? null,
    group: a.shared ? "all" : a.group?.name || "", status: a.admin_paused ? "admin_disabled" : a.status, sharing: a.sharing_enabled,
    limit: a.limit_pct, shared: a.shared, keyEnd: a.key_end || "", needsAttention: a.needs_attention,
    groupAccount: !a.shared && !a.owner, managedBy: a.managed_by?.name || "",
    windows: a.windows.map((w) => ({ name: WINDOW_NAME[w.window] || w.window, used: w.used_pct ?? 0, known: w.known, resetIn: minsUntil(w.reset_at) })),
    gifts: gifts.filter((g) => g.account.id === a.id).map((g) => ({ id: g.id, to: g.receiver.user_id, toName: g.receiver.name, pct: Number(g.amount), unit: g.unit, used: 0, approved: when(g.approved_at), every: "week" })),
    budget: a.weekly_budget_usd || 0, spent7d: a.spent_7d_usd || 0, price: a.price || null, models: a.models,
    slots: a.slots || 0, inflight: 0, pins: 0, groupCap: a.group_caps || {}, groupSpent: a.group_spent || {},
    groupUsed: a.group_used_pct || {}, signedOut: !!a.signed_out && !a.admin_paused, renewed: a.renewed_at ? when(a.renewed_at) : "",
  })));
}

async function loadKeys() {
  replace(KEYS, (await api.keys()).map((k) => ({ id: k.id, name: k.name, owner: k.owner.user_id, ownerName: k.owner.name,
    group: k.group?.name || "", created: when(k.created_at), lastUsedAt: k.last_used_at ? Date.parse(k.last_used_at) : null, lastUsed: k.last_used_at ? when(k.last_used_at) : "never", status: k.status })));
}

const CAP_LETTERS = { vision: "v", tools: "t", reasoning: "r", prompt_caching: "c", pdf: "p" };
const settingsOf = (x) => ({ ...(x.timeout != null && { timeout: x.timeout }), ...(x.stream_timeout != null && { streamTimeout: x.stream_timeout }) });

async function loadModels() {
  const m = await api.models();
  replace(MODELS_ALL, m.models.map((x) => ({ id: x.id, name: x.name, maker: x.maker, base: x.base || undefined, ctx: x.context || 0, out: x.max_output || 0, price: x.price,
    caps: Object.entries(CAP_LETTERS).filter(([k]) => x.caps[k]).map(([, l]) => l).join(""), groups: x.groups.map((g) => g.name), routes: x.routes, served: x.served })));
  assign(MAKERS, Object.fromEntries(Object.entries(m.makers).sort((a, b) => a[1].localeCompare(b[1]))));
  assign(ROUTES, Object.fromEntries(Object.entries(m.routes).map(([id, r]) => [id, { name: r.name, kind: r.kind, host: r.host || "", litellm: r.litellm, own: r.own_headers,
    headersAllowed: r.headers_allowed, accounts: r.accounts, groups: r.groups }])));
  assign(MODEL_SETTINGS, Object.fromEntries(Object.entries(m.model_settings).map(([id, v]) => [id, settingsOf(v)])));
  assign(ROUTE_SETTINGS, Object.fromEntries(Object.entries(m.routes).filter(([, r]) => Object.keys(settingsOf(r.settings)).length || r.settings.headers.length)
    .map(([id, r]) => [id, { ...settingsOf(r.settings), ...(r.settings.headers.length && { headers: r.settings.headers.map((name) => ({ name })) }) }])));
  Object.assign(GATEWAY, { timeout: m.gateway.timeout, streamTimeout: m.gateway.stream_timeout });
  replace(ALIASES, m.short_names.map((s) => ({ alias: s.name, target: s.target })));
  Object.assign(COST_MAP, { source: m.source?.name || "", version: m.source ? when(m.source.updated_at) : "", models: m.models.length });
}

async function loadRequests() {
  const r = await api.requests();
  Object.assign(REQUEST_COUNTS, r.counts);
  replace(REQUESTS, r.rows.map((x) => ({ at: Date.parse(x.when), t: when(x.when), who: x.user.name, group: x.group.name, kind: x.kind, what: x.what, model: x.model, account: x.account })));
}

async function loadHealth() {
  const rows = (await api.health()).checks;
  const diag = (c) => [["Code", c.code], ["Latency", c.latency_ms != null ? `${c.latency_ms} ms` : "n/a"], ["Last success", c.last_success ? when(c.last_success) : "never"],
    ...(c.last_failure ? [["Last failure", when(c.last_failure)]] : []), ...(c.correlation_id ? [["Correlation id", c.correlation_id]] : [])];
  replace(CHECKS, rows.map((c) => ({ id: c.id, name: c.name, ok: c.status === "healthy", line: c.reason, code: c.code,
    refused: c.id === "refused-edits", versions: c.id === "versions", router: c.id === "router", diag: diag(c) })));
  const refused = rows.find((c) => c.id === "refused-edits");
  replace(REFUSED, (refused?.details || []).map((d) => ({ at: Date.parse(d.when), t: when(d.when), who: d.who, method: d.method, path: d.path, page: "LiteLLM admin site" })));
  const router = rows.find((c) => c.id === "router");
  replace(ROUTER_SETTINGS, (router?.details || []).map((d) => [d.name, String(d.value)]));
  replace(VERSIONS, rows.filter((c) => ["versions", "litellm"].includes(c.id)).map((c) => ({ name: c.name, v: c.reason, note: "" })));
}

export async function loadAudit(params = {}) {
  replace(AUDIT, (await api.audit(params)).rows.map(auditRow));
}

const PAGES = { groups: [loadGroups, loadPeople], people: [loadPeople, loadGroups, loadKeys, loadAccounts], keys: [loadKeys],
  pool: [loadAccounts], models: [loadModels], requests: [loadRequests], health: [loadHealth, loadRequests], audit: [loadAudit] };

/** Everything (first load), or the data of one page after a change. Failures of one part leave its last copy. */
export async function load(tab = null) {
  const parts = tab ? PAGES[tab] || [] : [loadGroups, loadPeople, loadAccounts, loadKeys, loadModels, loadRequests, loadHealth, loadAudit];
  if (!tab) { await loadGroups(); await loadPeople(); }
  const rest = tab ? parts : parts.slice(2, -1);
  const out = await Promise.allSettled(rest.map((f) => f()));
  if (!tab) out.push(...await Promise.allSettled([loadAudit()])); // last: it names the people, groups and accounts loaded above
  return out.filter((r) => r.status === "rejected").map((r) => r.reason);
}
