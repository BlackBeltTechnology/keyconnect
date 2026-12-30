// The data every page must survive (every-page.spec.ts): nothing at all, accounts nobody owns, 60 people, very long
// names, one of each. `web`: overrides of the web client's mock API; `plugin`: the story of the plugin's fake API.
import { sharedLogin, story, type Story } from "./plugin-fake";
import type { Overrides } from "./web-api";

type Json = Record<string, any>;
const T0 = Date.now();
const iso = (mins: number) => new Date(T0 + mins * 60_000).toISOString();
const LONG = "Wolfeschlegelsteinhausenbergerdorffwelchevoralternwarengewissenhaftschafers Hubert Blaine";
const LONG_GROUP = "international-platform-engineer"; // 31 characters, the longest the plugin accepts
const LONG_ACCOUNT = "Subscription-of-the-whole-department-01"; // at most 40
const LONG_MODEL = "openrouter/some-very-long-vendor-name/an-extraordinarily-long-model-name-instruct-preview-20291231";
const sums = (requests = 0, cost = 0) => ({ requests, input: requests * 900, output: requests * 80, cache_read: requests * 300, cost });
const meta = (q: Json) => ({ scope: q.scope, range: q.range, bucket_s: 900, start: iso(-1440), end: iso(0), no_group: false });
const ok = (body: (q: Json) => Json) => (q: Json) => ({ status: 200, body: { meta: meta(q), ...body(q) } });
const points = (v: (i: number) => number | null) => Array.from({ length: 96 }, (_, i) => ({ t: iso((i - 96) * 15), v: v(i), p95: v(i), partial: false }));

const person = (user_id: string, name: string) => ({ user_id, name });
const member = (i: number, name: string, extra: Json = {}) => ({ user_id: `u-${i}`, name, email: `${name.toLowerCase().replace(/ /g, ".")}@northwind.dev`, email_verified: true, kind: "home", home_group: "platform", role: "member", status: "active", last_active_at: iso(-i * 700), ...extra });
const usageOf = (p: { user_id: string; name: string }, requests: number) => ({ person: p, requests, tokens: requests * 1000, cost_usd: requests / 9, own_accounts: 1, used_from_others_pct: requests ? 12 : 0, signed_in: true, last_sign_in: iso(-90) });
const groupAccount = (id: string, label: string, extra: Json = {}) => ({ id, label, provider: "claude", provider_name: "Claude", plan: "subscription_window", plan_name: null, status: "active", paused_by: null, limit_pct: 100, limit_min_pct: 10, limit_max_pct: 100,
  windows: [{ window: "5h", used_pct: null, reset_at: null, known: false }], managed_by: null, ...extra });
const shared = (id: string, label: string, extra: Json = {}) => ({ id, label, provider: "deepseek", provider_name: "DeepSeek", family: "deepseek", plan: "metered", status: "active", sharing_enabled: true, limit_pct: null, windows: [], owner: null, managed_by: null, shared_all: true, ...extra });

const ADMIN = { is_admin: true, is_group_admin: true, name: "Ana Kovacs", litellm_admin_url: "https://litellm.example.com/ui" };
const EMPTY_KPI: Overrides = {
  usage: ok(() => ({ totals: sums(), previous: sums(), sources: { own: sums(), gift: sums(), spare: sums() }, hours: null, series: {}, models: [] })),
  performance: ok(() => ({ latency_p50_ms: null, latency_p95_ms: null, ttft_p50_ms: null, ttft_p95_ms: null, output_speed_p50_tps: null, latency_over_time: [], ttft_over_time: [], by_model: { latency: {}, ttft: {}, speed: {} }, models: [] })),
  reliability: ok(() => ({ success_rate: null, errors: 0, failover_count: 0, sticky_rate: null, accounts_in_cooldown: 0, errors_over_time: [], sticky_over_time: [] })),
  accounts: ok(() => ({ accounts: [] })),
  people: ok(() => ({ people: [] })),
  filters: () => ({ status: 200, body: { models: [], people: [] } }),
  "model-insight": { fetched_at: null, attribution: "Data from Artificial Analysis", attribution_url: "https://artificialanalysis.ai", models: [] },
};
/** One model, answered by a source only, with a refusal: every number that can be missing is. */
const oneModel = (model: string, source: string): Overrides => ({
  usage: ok(() => ({ totals: sums(3, 9), previous: sums(), sources: { own: sums(), gift: sums(), spare: sums(), [source]: sums(2, 9), none: sums(1) }, hours: null,
    series: { [model]: points(() => 0).map(({ t }, i) => ({ t, ...sums(i === 90 ? 3 : 0, i === 90 ? 9 : 0) })) }, models: [{ model, ...sums(3, 9), estimate: true }] })),
  performance: ok(() => ({ latency_p50_ms: 900, latency_p95_ms: null, ttft_p50_ms: null, ttft_p95_ms: null, output_speed_p50_tps: null, latency_over_time: points((i) => (i === 90 ? 900 : null)), ttft_over_time: points(() => null),
    by_model: { latency: { [model]: points((i) => (i === 90 ? 900 : null)) }, ttft: {}, speed: {} }, models: [{ model, ttft_p50_ms: null, ttft_p95_ms: null, latency_p50_ms: 900, output_speed_p50_tps: null, room: [] }] })),
  reliability: ok(() => ({ success_rate: 0.67, errors: 1, failover_count: null, sticky_rate: null, accounts_in_cooldown: 1, errors_over_time: [{ name: "gateway_refusal", points: points((i) => (i === 90 ? 1 : 0)) }], sticky_over_time: points(() => null) })),
});
const crowd = Array.from({ length: 60 }, (_, i) => `${["Ada", "Bo", "Cy", "Dee", "Eli", "Fay"][i % 6]} ${["Archer", "Berg", "Costa", "Dahl", "Endo", "Farkas", "Gruber", "Haas", "Ito", "Jung"][Math.floor(i / 6)]}`);

const pluginPerson = (id: string, name: string, extra: Json = {}): Json => ({ id, name, email: `${name.toLowerCase().replace(/ /g, ".")}@northwind.dev`, home: "g-platform", ask: [], roles: [], status: "active", ...extra });
const change = (fn: (s: Story) => void) => () => { const s = story(); fn(s); return s; };

export const DATA: Record<string, { web: Overrides; plugin: () => Story }> = {
  usual: { web: { me: ADMIN }, plugin: () => story() },
  empty: {
    web: { me: { ...ADMIN, open_asks: 0 }, ...EMPTY_KPI, keys: [], devices: [], groupMembers: [], groupLinks: [], groupAudit: [], groupAccounts: [],
      groupSharing: { accounts: [], gifts: [], asks: [] }, previewOptions: { people: [], models: [] } },
    plugin: () => { const s = story({ empty: true }); s.health = []; s.shortNames = {}; s.modelSettings = {}; s.routeSettings = {}; s.noModels = true; s.noRequests = true; return s; },
  },
  "no owner": {
    web: { me: ADMIN, ...oneModel("deepseek/deepseek-chat", "shared"), accounts: ok(() => ({ accounts: [] })),
      groupAccounts: [groupAccount("ga-1", "Team Claude"), groupAccount("ga-2", "Team key", { plan: "metered", windows: [], limit_pct: null, status: "refresh_failing" })],
      groupSharing: { accounts: [shared("a-1", "Company DeepSeek"), shared("a-2", "Company Claude", { plan: "subscription_window", windows: [{ window: "7d", used_pct: null, reset_at: null, known: false }] })], gifts: [], asks: [] },
      groupAudit: [{ at: iso(-5), actor: "", source: "config", action: "Sharing rules changed", subject: "", before: "", after: "", link: { made_by: "", created_at: iso(-50) }, outcome: "done" }] },
    plugin: change((s) => {
      s.accounts = [...s.accounts.filter((a) => !a.owner), { ...s.accounts.find((a) => a.id === "a-team-claude")!, id: "a-team-2", label: "Nobody manages this", managed_by: null, limit_pct: null, windows: [] },
        sharedLogin("a-login", "Company Claude", "anthropic", true), { ...sharedLogin("a-login-2", "Company ChatGPT", "chatgpt"), managed_by: null, renewed_at: null, windows: [] }];
      s.gifts = []; s.keys = [{ id: "k-9", name: "old", owner: "u-gone", group: null, status: "suspended" }];
      s.audit = [{ id: 3, when: iso(-5), who: "KeyConnect", actor: "keyconnect", source: "config", action: "group.rules", object: null, group: null, outcome: "done", before: null, after: null },
        { id: 4, when: iso(-6), who: "Ben Okafor", actor: "u-ben", source: "LiteLLM plugin", action: "account.disconnect", object: { type: "account", id: "gone" }, group: null, outcome: "done", before: { limit_pct: null }, after: null }];
    }),
  },
  "60 people": {
    web: { me: ADMIN, groupMembers: crowd.map((n, i) => member(i, n)), people: ok(() => ({ people: crowd.map((n, i) => usageOf(person(`u-${i}`, n), i * 7)) })),
      filters: () => ({ status: 200, body: { models: ["openai/gpt-5.1"], people: crowd.map((n, i) => person(`u-${i}`, n)) } }) },
    plugin: change((s) => { s.people.push(...crowd.map((n, i) => pluginPerson(`u-${i}`, n))); s.keys.push(...crowd.map((_, i) => ({ id: `k-c${i}`, name: "laptop", owner: `u-${i}`, group: "g-platform", status: "active" }))); }),
  },
  "long names": {
    web: { me: { ...ADMIN, name: LONG, group: { id: "g-platform", name: LONG_GROUP }, groups: [{ id: "g-platform", name: LONG_GROUP }], open_asks: 1 }, groupName: LONG_GROUP, ...oneModel(LONG_MODEL, "gift"),
      groupMembers: [member(0, LONG), member(1, LONG, { kind: "ask_only", home_group: LONG_GROUP, email: null }), member(2, LONG, { email_verified: false, role: "group_admin" })],
      groupLinks: [{ id: "il-1", made_by: { ...person("u-0", LONG), former: false }, created_at: iso(-60), expires_at: iso(900), max_uses: 1, uses: 1, status: "used_up", used_by: LONG }],
      groupAudit: [{ at: iso(-5), actor: LONG, source: "web (group admin)", action: "Role given", subject: LONG, before: "", after: "role group-admin", link: null, outcome: "done" }],
      groupAccounts: [groupAccount("ga-1", LONG_ACCOUNT, { status: "needs_login", managed_by: person("u-0", LONG) })],
      groupSharing: { accounts: [shared("a-1", LONG_ACCOUNT, { owner: person("u-0", LONG), shared_all: false })], gifts: [{ giver: LONG, receiver: LONG, account_label: LONG_ACCOUNT, amount: 5, unit: "usd", status: "paused", ends_at: null }],
        asks: [{ asker: LONG, owner: LONG, account_label: LONG_ACCOUNT, amount: 5, unit: "pct", duration: "until_stopped", expires_at: iso(90) }] },
      previewOptions: { people: [{ ...person("u-0", LONG), shares: [LONG_ACCOUNT] }], models: [LONG_MODEL] },
      keys: [{ id: "k-1", name: "a-key-name-that-somebody-typed-without-any-space-at-all-in-it", prefix: "sk-kc-7Hq2", status: "active", models: "All models of your group", created_at: iso(-90), last_used_at: null }],
      people: ok(() => ({ people: [usageOf(person("u-0", LONG), 1_234_567)] })), filters: () => ({ status: 200, body: { models: [LONG_MODEL], people: [person("u-0", LONG)] } }),
      accounts: ok(() => ({ accounts: [{ id: "a-1", label: LONG_ACCOUNT, provider_name: "Claude", owner: person("u-0", LONG), plan: "subscription_window", status: "needs_login", windows: [{ window: "5h", used_pct: null, reset_at: null, owner_pct: 0, gifts_pct: 0, group_pct: 0, outside_pct: 0 }, { window: "7d", used_pct: 97, reset_at: iso(90), owner_pct: 40, gifts_pct: 20, group_pct: 20, outside_pct: 17 }], spend_7d_usd: null, weekly_budget_usd: null, value_this_month_usd: 12345, fee_usd: 200 }] })) },
    plugin: change((s) => {
      s.me.name = LONG; s.groups[0].name = LONG_GROUP;
      s.people.forEach((p) => { p.name = LONG; p.email = `${LONG.replace(/ /g, ".")}@northwind.dev`; }); s.accounts.forEach((a) => { a.label = LONG_ACCOUNT; }); s.keys.forEach((k) => { k.name = LONG_ACCOUNT; });
      s.links[0].made_by.name = LONG; s.audit.forEach((e) => { e.who = LONG; });
      s.accounts.filter((a) => a.shared).forEach((a) => { a.group_caps = { [LONG_GROUP]: 40 }; a.group_spent = { [LONG_GROUP]: 30 }; });
    }),
  },
};
