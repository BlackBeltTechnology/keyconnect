// Mock of the group admin routes (/api/web/group/*, /api/web/invite-links*, /api/web/invites*) for vitest and the
// Playwright `mockApi` pages. Shapes follow server/api/openapi.json (routes/web/group.py, routes/web/invites.py).
// One story (the approved mock mockups/admin-surfaces): Ana Kovacs is group admin of platform.
const T0 = Date.UTC(2025, 10, 17, 12, 0, 0);
const at = (minsFromNow) => new Date(T0 + minsFromNow * 60_000).toISOString();
const DEFAULT_ORDER = [{ key: "reset", dir: "asc" }, { key: "headroom", dir: "desc" }];

export const GROUP_RULES = {
  highestLimit: 80, defaultLimit: 50, biggestGift: 50, leftoverMargin: 10, askExpiryDays: 7,
  providerHighestLimit: { anthropic: 70 }, sortKeys: ["reset", "headroom", "planType", "provider", "capacity", "owner"],
  spareOrder: [{ key: "headroom", dir: "desc" }],
};

const ME_GA = { user_id: "u-ana", name: "Ana Kovacs", is_group_admin: true };
const person = (user_id, name) => ({ user_id, name });

export function groupState(overrides = {}) {
  return {
    rules: structuredClone(overrides.groupRules || GROUP_RULES),
    rev: 1,
    mail: overrides.mail ?? false,
    maxDays: overrides.maxDays ?? 7,
    members: overrides.groupMembers || [
      { user_id: "u-ana", name: "Ana Kovacs", email: "ana.kovacs@northwind.dev", kind: "home", home_group: "platform", role: "group_admin", status: "active", last_active_at: at(-2) },
      { user_id: "u-ben", name: "Ben Okafor", email: "ben.okafor@northwind.dev", kind: "home", home_group: "platform", role: "member", status: "active", last_active_at: at(-90) },
      { user_id: "u-bob", name: "Bob Meyer", email: "bob.meyer@northwind.dev", kind: "home", home_group: "platform", role: "member", status: "active", last_active_at: null },
      { user_id: "u-mei", name: "Mei Tanaka", email: "mei.tanaka@northwind.dev", kind: "home", home_group: "platform", role: "member", status: "active", last_active_at: at(-3000) },
      { user_id: "u-sofia", name: "Sofia Brandt", email: null, kind: "ask_only", home_group: "design", role: "member", status: "active", last_active_at: at(-400) },
    ],
    invites: overrides.groupInvites || [
      { id: "inv-1", kind: "ask_only", person: "Tomás Silva", home_group: "data", status: "pending", sent_at: at(-1440), expires_at: at(6 * 1440),
        invite_again_at: null, made_by: { user_id: "u-ana", name: "Ana Kovacs", former: false } },
    ],
    links: overrides.groupLinks || [
      { id: "il-1", made_by: { user_id: "u-ana", name: "Ana Kovacs", former: false }, created_at: at(-2000), expires_at: at(8000), max_uses: 10, uses: 3, status: "live" },
    ],
    audit: overrides.groupAudit || [
      { at: at(-60), actor: "Ana Kovacs", source: "web (group admin)", action: "Spare order changed", subject: "", before: "Expiring tokens first", after: "Most room left first", link: null, outcome: "done" },
      { at: at(-200), actor: "Lea Roth", source: "web", action: "Joined through invite link", subject: "Lea Roth", before: "", after: "", link: { made_by: "Ana Kovacs", created_at: at(-2000) }, outcome: "done" },
    ],
    sharing: overrides.groupSharing || {
      accounts: [
        { id: "a-1", label: "Claude Max 20x", provider: "claude", provider_name: "Claude", family: "anthropic", plan: "subscription_window", status: "active", sharing_enabled: true, limit_pct: 60,
          windows: [{ window: "5h", used_pct: 40, reset_at: at(90), known: true }, { window: "7d", used_pct: 32, reset_at: at(3000), known: true }], owner: person("u-ben", "Ben Okafor") },
        { id: "a-2", label: "Team OpenAI key", provider: "openai", provider_name: "OpenAI", family: "openai", plan: "metered", status: "paused", sharing_enabled: true, limit_pct: null, windows: [], owner: person("u-mei", "Mei Tanaka") },
      ],
      gifts: [{ giver: "Ben Okafor", receiver: "Mei Tanaka", account_label: "Claude Max 20x", amount: 20, unit: "pct", status: "active", ends_at: null }],
      asks: [{ asker: "Bob Meyer", owner: "Ben Okafor", account_label: "Claude Max 20x", amount: 10, unit: "pct", duration: "1d", expires_at: at(2000) }],
    },
    options: overrides.previewOptions || {
      people: [person("u-ana", "Ana Kovacs"), person("u-ben", "Ben Okafor"), person("u-bob", "Bob Meyer"), person("u-mei", "Mei Tanaka")]
        .map((p) => ({ ...p, shares: p.user_id === "u-ben" ? ["Claude Max 20x"] : p.user_id === "u-mei" ? [] : p.user_id === "u-ana" ? ["Ana's ChatGPT Pro"] : [] })),
      models: ["anthropic/claude-sonnet-4-5", "openai/gpt-5.1"],
    },
    accounts: overrides.groupAccounts || structuredClone(GROUP_ACCOUNTS),
    accountFail: overrides.groupAccountFail || null, // status every account change answers (tests)
    noLink: overrides.groupLoginNoLink || false, // the server dropped a non-https sign-in link (tests)
    logins: {},
    cards: overrides.invitationCards || [],
    join: overrides.join || null, // { token, info, accept }
  };
}

// group accounts (task 9.10): owned by the group, "Managed by" the admin who connected them
const GROUP_ACCOUNTS = [
  { id: "ga-1", label: "Team Claude", provider: "claude", provider_name: "Claude", plan: "subscription_window", plan_name: "Max 20x", status: "needs_login", paused_by: null,
    limit_pct: 100, limit_min_pct: 10, limit_max_pct: 100, windows: [{ window: "5h", used_pct: 0, reset_at: at(200), known: true }, { window: "7d", used_pct: 41, reset_at: at(4000), known: true }], managed_by: person("u-ana", "Ana Kovacs") },
  { id: "ga-2", label: "Team OpenAI key", provider: "openai_api", provider_name: "OpenAI", plan: "metered", plan_name: null, status: "active", paused_by: null,
    limit_pct: 100, limit_min_pct: 10, limit_max_pct: 100, windows: [], managed_by: person("u-ana", "Ana Kovacs") },
  { id: "ga-3", label: "DeepSeek for builds", provider: "deepseek", provider_name: "DeepSeek", plan: "metered", plan_name: null, status: "paused", paused_by: "keyconnect",
    limit_pct: 60, limit_min_pct: 10, limit_max_pct: 100, windows: [], managed_by: person("u-ben", "Ben Okafor") },
];
const KEY_FIELD = { name: "api_key", label: "API key", kind: "secret", required: true, hint: null, options: null };
export const GROUP_PROVIDERS = [
  { id: "claude", name: "Claude", subscription: true, sign_in: "paste", needs_weekly_budget: false, fields: [] },
  { id: "chatgpt", name: "ChatGPT", subscription: true, sign_in: "device", needs_weekly_budget: false, fields: [] },
  { id: "copilot", name: "GitHub Copilot", subscription: true, sign_in: "device", needs_weekly_budget: false, fields: [] },
  { id: "openai_api", name: "OpenAI", subscription: false, sign_in: "api_key", needs_weekly_budget: false, fields: [KEY_FIELD] },
  { id: "deepseek", name: "DeepSeek", subscription: false, sign_in: "api_key", needs_weekly_budget: false, fields: [KEY_FIELD] },
  { id: "mistral", name: "Mistral", subscription: false, sign_in: "api_key", needs_weekly_budget: false, fields: [KEY_FIELD] },
];
const DEVICE_URI = { chatgpt: "https://auth.openai.com/codex/device", copilot: "https://github.com/login/device" };

function groupAccounts(g, method, p, body) {
  const sorted = () => [...g.accounts].sort((a, b) => (b.status === "needs_login") - (a.status === "needs_login") || a.label.localeCompare(b.label));
  const startLogin = (provider, label, accountId) => {
    const prov = GROUP_PROVIDERS.find((x) => x.id === provider);
    const id = `gl-${Object.keys(g.logins).length + 1}`;
    g.logins[id] = { provider, label, accountId, polls: 0 };
    if (g.noLink) return json(201, { login_id: id, kind: prov.sign_in === "device" ? "device" : "paste", authorize_url: null, verification_uri: null, user_code: "KQ7M-4TZP", interval_s: 1, expires_in_s: 900 });
    return prov.sign_in === "device"
      ? json(201, { login_id: id, kind: "device", authorize_url: null, verification_uri: DEVICE_URI[provider], user_code: "KQ7M-4TZP", interval_s: 1, expires_in_s: 900 })
      : json(201, { login_id: id, kind: "paste", authorize_url: `https://claude.ai/oauth/authorize?state=${id}`, verification_uri: null, user_code: null, interval_s: null, expires_in_s: null });
  };
  const finish = (id) => {
    const l = g.logins[id];
    let a = l.accountId && g.accounts.find((x) => x.id === l.accountId);
    if (a) a.status = "active";
    else {
      const prov = GROUP_PROVIDERS.find((x) => x.id === l.provider);
      a = { ...structuredClone(GROUP_ACCOUNTS[0]), id: `ga-${g.accounts.length + 9}`, label: l.label || prov.name, provider: prov.id, provider_name: prov.name, status: "active", windows: [] };
      g.accounts.push(a);
    }
    l.done = a;
    return { login_id: id, status: "done", account_id: a.id, message: null, account_label: a.label };
  };
  if (p === "/api/web/group/accounts" && method === "GET") return json(200, sorted());
  if (p === "/api/web/group/providers" && method === "GET") return json(200, GROUP_PROVIDERS);
  if (p === "/api/web/group/accounts" && method === "POST") {
    const prov = GROUP_PROVIDERS.find((x) => x.id === body.provider_id);
    if (!body.api_key) return err(400, "keyconnect_bad_request", "Paste the API key");
    const a = { ...structuredClone(GROUP_ACCOUNTS[1]), id: `ga-${g.accounts.length + 9}`, label: body.label || prov.name, provider: prov.id, provider_name: prov.name, managed_by: person("u-ana", "Ana Kovacs") };
    g.accounts.push(a);
    return json(201, a);
  }
  if (p === "/api/web/group/logins" && method === "POST") {
    if (!body.terms_confirmed) return err(400, "keyconnect_bad_request", "Confirm the provider-terms warning first.");
    return startLogin(body.provider_id, body.label, null);
  }
  let m = p.match(/^\/api\/web\/group\/logins\/([^/]+)(\/redirect)?$/);
  if (m) {
    const l = g.logins[m[1]];
    if (!l) return err(404, "keyconnect_not_found", "Not found");
    if (m[2] && method === "POST") return /[?&]code=/.test(body.redirect_url) ? json(200, finish(m[1])) : json(200, { login_id: m[1], status: "failed", account_id: null, message: "That address has no sign-in code. Copy the whole address." });
    if (method === "GET") {
      if (l.done) return json(200, { login_id: m[1], status: "done", account_id: l.done.id, message: null, account_label: l.done.label });
      const device = GROUP_PROVIDERS.find((x) => x.id === l.provider).sign_in === "device";
      return json(200, device && ++l.polls >= 2 ? finish(m[1]) : { login_id: m[1], status: "pending", account_id: null, message: null });
    }
  }
  m = p.match(/^\/api\/web\/group\/accounts\/([^/]+)(\/relogin)?$/);
  if (m) {
    const a = g.accounts.find((x) => x.id === decodeURIComponent(m[1]));
    if (!a) return err(404, "keyconnect_not_found", "Account not found");
    if (m[2] && method === "POST") return startLogin(a.provider, a.label, a.id);
    if (g.accountFail) return err(g.accountFail, "keyconnect_conflict", "A realm admin paused this account.");
    if (method === "PATCH") {
      if (body.label != null) a.label = body.label;
      if (body.limit_pct != null) a.limit_pct = body.limit_pct;
      if (body.paused != null) { a.status = body.paused ? "paused" : "active"; a.paused_by = body.paused ? "keyconnect" : null; }
      return json(200, a);
    }
    if (method === "DELETE") { g.accounts = g.accounts.filter((x) => x !== a); return json(204, null); }
  }
  return undefined;
}

const LIFETIMES = [["1h", 1 / 24], ["1d", 1], ["7d", 7], ["14d", 14], ["30d", 30]];
const lifetimes = (max) => LIFETIMES.filter(([, d]) => d <= max).map(([k]) => k);
const json = (status, body) => ({ status, body });
const err = (status, type, message, extra = {}) => json(status, { error: { type, message, code: status, ...extra } });
const token = (g) => `t${g.rev}`;
const settings = (g) => ({ group: { id: "g-platform", name: "platform" }, rules: g.rules, token: token(g), default_order: DEFAULT_ORDER,
  invite_link_max_days: g.maxDays, invite_link_lifetimes: lifetimes(g.maxDays), mail: g.mail });
const audit = (g, action, before, after, subject = "") => g.audit.unshift({ at: at(0), actor: ME_GA.name, source: "web (group admin)", action, subject, before, after, link: null, outcome: "done" });
// keyconnect-api answers JSON objects with sorted keys ({"dir", "key"}), like the real server
const sortedKeys = (v) => (Array.isArray(v) ? v.map(sortedKeys) : v && typeof v === "object" ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, sortedKeys(v[k])])) : v);
const words = (order) => (JSON.stringify(order) === JSON.stringify(DEFAULT_ORDER) ? "Expiring tokens first"
  : JSON.stringify(order) === JSON.stringify([{ key: "headroom", dir: "desc" }]) ? "Most room left first" : "Custom order");

/** Ranks the fixture accounts like the server's preview (enough for the UI: owner first, then reset or room). */
function preview(g, body) {
  const accts = [
    { label: "Claude Max 20x", owner: "Ben Okafor", owner_id: "u-ben", ok: !body.full, reset: 90, room: 20 },
    { label: "Ana's ChatGPT Pro", owner: "Ana Kovacs", owner_id: "u-ana", ok: true, reset: 3000, room: 55 },
  ].filter((a) => a.owner_id !== body.user_id);
  const order = body.spareOrder || [];
  const first = order[0]?.key === "owner" ? order[0].rank || [] : [];
  const rest = first.length ? order.slice(1) : order;
  const key = rest[0]?.key === "reset" ? (a) => a.reset : (a) => -a.room;
  const ok = accts.filter((a) => a.ok).sort((a, b) => {
    const fa = first.indexOf(a.owner_id), fb = first.indexOf(b.owner_id);
    if ((fa < 0) !== (fb < 0)) return fa < 0 ? 1 : -1;
    if (fa >= 0 && fb >= 0) return fa - fb;
    return key(a) - key(b);
  });
  const ranked = [...ok.map((a, i) => ({ ...a, picked: i === 0, reason: null })), ...accts.filter((a) => !a.ok).map((a) => ({ ...a, picked: false, reason: "At its limit for others" }))];
  return {
    choice: ok[0] ? { label: ok[0].label, owner: ok[0].owner, owner_id: ok[0].owner_id } : null,
    no_room: !ok[0],
    ranked: ranked.map(({ label, owner, owner_id, ok: o, picked, reason }) => ({ label, owner, owner_id, ok: o, picked, reason, values: null })),
    tried_first: first.map((uid) => {
      const p = g.options.people.find((x) => x.user_id === uid);
      const row = { user_id: uid, name: p?.name || "", accounts: p?.shares || [], skipped: ranked.filter((r) => r.owner_id === uid && !r.ok).map((r) => ({ label: r.label, reason: r.reason })) };
      if (!row.accounts.length) row.note = "Shares no account, so this changes nothing";
      return row;
    }),
  };
}

/** Returns a response, or undefined when the route is not one of these. */
export function handleGroup(g, me, method, p, body) {
  if (p === "/api/web/invites" && method === "GET") return json(200, g.cards);
  let m = p.match(/^\/api\/web\/invites\/([^/]+)\/(accept|decline)$/);
  if (m && method === "POST") {
    const card = g.cards.find((c) => c.id === decodeURIComponent(m[1]));
    if (!card) return err(404, "keyconnect_not_found", "This invitation is no longer open");
    g.cards = g.cards.filter((c) => c !== card);
    return m[2] === "accept" ? json(200, { group: card.group, membership: "ask_only" }) : json(204, null);
  }
  // join page
  m = p.match(/^\/api\/web\/invite-links\/([^/]+)(\/hold|\/accept)?$/);
  if (m && (m[1] === "held" || (g.join && m[1] === g.join.token))) {
    const j = g.join;
    if (!j) return err(404, "keyconnect_not_found", "This invite link is invalid or has expired");
    if (m[1] === "held" && !j.held) return err(404, "keyconnect_not_found", "This invite link is invalid or has expired");
    if (method === "GET" && !m[2]) return json(200, { ...j.info, signed_in: !!me });
    if (method === "POST" && m[2] === "/hold") { j.held = true; return json(200, { login: "/api/web/auth/login?return_to=/join", signup: "/api/web/auth/login?return_to=/join&create=1" }); }
    if (method === "POST" && (m[2] === "/accept" || (m[1] === "held" && p.endsWith("/accept")))) return j.accept ? j.accept() : json(200, { group: { id: "g-design", name: j.info.group }, membership: "ask_only" });
  }
  if (p === "/api/web/invite-links/held/accept" && method === "POST" && g.join?.held) return g.join.accept ? g.join.accept() : json(200, { group: { id: "g-design", name: g.join.info.group }, membership: "ask_only" });
  if (/^\/api\/web\/invite-links\/[A-Za-z0-9_-]{20,}(\/.*)?$/.test(p)) return err(404, "keyconnect_not_found", "This invite link is invalid or has expired");
  if (!p.startsWith("/api/web/group") && !p.startsWith("/api/web/invite-links")) return undefined;
  if (!me?.is_group_admin) return err(403, "keyconnect_forbidden", "Only a group admin of this group can do this");
  if (method === "GET" && p === "/api/web/group") return json(200, settings(g));
  const ga = groupAccounts(g, method, p, body);
  if (ga) return ga;
  if (method === "PUT" && p === "/api/web/group/settings") {
    if (body.token !== token(g)) return err(409, "keyconnect_conflict", "Changed by someone else, reload");
    if (body.defaultLimit != null && body.defaultLimit > g.rules.highestLimit) return err(400, "keyconnect_bad_request", "Invalid sharing rules");
    if (body.defaultLimit != null && body.defaultLimit !== g.rules.defaultLimit) { audit(g, "Default limit changed", `${g.rules.defaultLimit}%`, `${body.defaultLimit}%`); g.rules.defaultLimit = body.defaultLimit; g.rev++; }
    if (body.spareOrder && JSON.stringify(body.spareOrder) !== JSON.stringify(g.rules.spareOrder)) { audit(g, "Spare order changed", words(g.rules.spareOrder), words(body.spareOrder)); g.rules.spareOrder = sortedKeys(body.spareOrder); g.rev++; }
    return json(200, settings(g));
  }
  if (method === "GET" && p === "/api/web/group/members") return json(200, { members: g.members, invites: g.invites });
  if (method === "POST" && p === "/api/web/group/lookup") {
    const email = body.email.trim().toLowerCase();
    if (email === "ben.okafor@northwind.dev") return err(409, "keyconnect_conflict", "Already in platform");
    if (email === "tomas.silva@northwind.dev") return err(409, "keyconnect_conflict", "Tomás Silva is already invited");
    if (email === "sofia.brandt@northwind.dev" || email === "priya.nair@northwind.dev") {
      return json(200, { kind: "existing", email, person: { user_id: "u-priya", name: email.startsWith("sofia") ? "Sofia Brandt" : "Priya Nair", home_group: "design" } });
    }
    return json(200, { kind: "new", email, person: null });
  }
  if (method === "POST" && p === "/api/web/group/people") {
    const inv = { id: `inv-${g.invites.length + 2}`, kind: "email", person: body.email, home_group: null, status: "pending", sent_at: at(0), expires_at: at(7 * 1440), invite_again_at: null, made_by: { user_id: "u-ana", name: "Ana Kovacs", former: false } };
    g.invites.unshift(inv); audit(g, "Email invite sent", "", "joins as home group, pending", body.email);
    return json(201, { invite_id: inv.id, emailed: g.mail, join_url: g.mail ? null : "https://keyconnect.example.com/join/Rk2vXq8LmT0pZc4NwHy7sAb3Rk2vXq8LmT0pZc4NwHy" });
  }
  if (method === "POST" && p === "/api/web/group/invites") {
    const inv = { id: `inv-${g.invites.length + 2}`, kind: "ask_only", person: "Priya Nair", home_group: "design", status: "pending", sent_at: at(0), expires_at: at(7 * 1440), invite_again_at: null, made_by: { user_id: "u-ana", name: "Ana Kovacs", former: false } };
    g.invites.unshift(inv); audit(g, "Invite sent", "", "ask-only, pending", "Priya Nair");
    return json(201, { invite_id: inv.id });
  }
  m = p.match(/^\/api\/web\/group\/invites\/([^/]+)$/);
  if (m && method === "DELETE") { const i = g.invites.find((x) => x.id === decodeURIComponent(m[1])); if (i) { i.status = "withdrawn"; audit(g, "Invite withdrawn", "pending", "withdrawn", i.person); } return json(204, null); }
  m = p.match(/^\/api\/web\/group\/members\/([^/]+)$/);
  if (m && method === "DELETE") {
    const mem = g.members.find((x) => x.user_id === decodeURIComponent(m[1]));
    if (mem?.kind === "home") return err(403, "keyconnect_forbidden", "Only an admin can remove a home member");
    g.members = g.members.filter((x) => x !== mem); audit(g, "Ask-only member removed", "ask-only", "removed", mem?.name || "");
    return json(204, null);
  }
  if (method === "GET" && p === "/api/web/group/sharing") return json(200, g.sharing);
  if (method === "GET" && p === "/api/web/group/audit") return json(200, g.audit);
  if (method === "GET" && p === "/api/web/group/preview-options") return json(200, g.options);
  if (method === "POST" && p === "/api/web/group/preview") return json(200, preview(g, body));
  if (method === "GET" && p === "/api/web/invite-links") return json(200, { group: { id: "g-platform", name: "platform" }, max_days: g.maxDays, lifetimes: lifetimes(g.maxDays), uses: [1, 5, 10, 25, 50, null], links: g.links });
  if (method === "POST" && p === "/api/web/invite-links") {
    if (!lifetimes(g.maxDays).includes(body.lifetime)) return err(422, "keyconnect_bad_request", `Your admin allows invite links of at most ${g.maxDays} days`);
    const days = LIFETIMES.find(([k]) => k === body.lifetime)[1];
    const link = { id: `il-${g.links.length + 2}`, made_by: { user_id: "u-ana", name: "Ana Kovacs", former: false }, created_at: at(0), expires_at: at(days * 1440), max_uses: body.max_uses, uses: 0, status: "live" };
    g.links.unshift(link); audit(g, "Invite link created", "", body.max_uses ? `up to ${body.max_uses} people` : "no limit on people", "");
    return json(201, { link, url: "https://keyconnect.example.com/join/q8Zt3VnR0mKa7xYc2LwP5eJh9sGd1BfU4oNiTyE6Hk" });
  }
  m = p.match(/^\/api\/web\/invite-links\/([^/]+)$/);
  if (m && method === "DELETE") { const l = g.links.find((x) => x.id === decodeURIComponent(m[1])); if (l) { l.status = "revoked"; audit(g, "Invite link revoked", "live", "revoked", ""); } return json(204, null); }
  return err(404, "keyconnect_not_found", "Not found");
}
