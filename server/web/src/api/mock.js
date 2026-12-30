// Mock keyconnect-api for vitest and for Playwright route interception while the /api/web/* handlers are
// 501 stubs. Shapes follow server/api/openapi.json (response models in routes/web/*.py, kpi.py, releases.py).
// createMock(overrides) returns a stateful handler; `overrides` replaces whole responses by key.
import { groupState, handleGroup } from "./mock-group.js";

const RANGES = { "1h": [60, 60], "24h": [96, 900], "7d": [168, 3600], "30d": [30, 86400] };
const END = Date.UTC(2025, 10, 17, 12, 0, 0) / 1000;

const points = (range, base, swing, phase = 0) => {
  const [n, step] = RANGES[range] || RANGES["24h"];
  return Array.from({ length: n }, (_, i) => ({
    t: new Date((END - (n - i) * step) * 1000).toISOString(),
    v: Math.max(0, Math.round((base + swing * Math.sin(i / 5 + phase)) * 100) / 100),
    partial: i === n - 1,
  }));
};
const withP95 = (p50, p95) => p50.map((p, i) => ({ ...p, p95: p95[i].v }));
const meta = (q) => ({ scope: q.scope || "me", range: q.range || "24h", bucket_s: (RANGES[q.range] || RANGES["24h"])[1],
  start: new Date((END - 86400) * 1000).toISOString(), end: new Date(END * 1000).toISOString(), no_group: false });

export const ME = { user_id: "u-ana", name: "Ana Lima", email: "ana@example.com", group: { id: "g-platform", name: "platform" },
  group_state: "one", is_admin: false, csrf_token: "csrf-test-token", open_asks: 0,
  groups: [{ id: "g-platform", name: "platform" }, { id: "g-data", name: "data" }] };

const iso = (minsAgo) => new Date((END - minsAgo * 60) * 1000).toISOString();
const VERSION = "0.9.0";
// `file_name`: the release name plus this server's address, as the browser saves it; the URL keeps the release name.
const inst = (os, arch, format, name, size_bytes) => ({ os, arch, format, file_name: name.replace(/\.(?=[^.]+$)/, "@keyconnect.example.com."), size_bytes, sha256: "0".repeat(64),
  url: `/downloads/${VERSION}/${name}?expires=1763380800&sig=test`,
  signature_url: format === "deb" || format === "AppImage" ? `/downloads/${VERSION}/${name}.asc?expires=1763380800&sig=test` : null });

const GH = `https://github.com/BlackBeltTechnology/keyconnect/releases/download/v${VERSION}`;
const imagesFile = (arch) => ({ kind: "images", arch, file_name: `keyconnect-server-images-${VERSION}-${arch}.tar.gz`, size_bytes: null, sha256: "",
  url: `${GH}/keyconnect-server-images-${VERSION}-${arch}.tar.gz`, signature_url: `${GH}/keyconnect-server-images-${VERSION}-${arch}.tar.gz.asc` });
const SERVER = [
  { kind: "bundle", arch: null, file_name: `keyconnect-server-${VERSION}.tar.gz`, size_bytes: 412_000, sha256: "0".repeat(64),
    url: `/downloads/${VERSION}/keyconnect-server-${VERSION}.tar.gz?expires=1763380800&sig=test`,
    signature_url: `/downloads/${VERSION}/keyconnect-server-${VERSION}.tar.gz.asc?expires=1763380800&sig=test` },
  imagesFile("amd64"), imagesFile("arm64"),
];

export const DOWNLOADS = { version: VERSION, server: SERVER, gpg_fingerprint: "7A3C 91E2 4B0D 5F68 C1A9  2E47 D803 6B5F 19C4 E2A0",
  gpg_public_key_url: `/updates/${VERSION}/keyconnect-release.asc`, sha256sums_url: `/updates/${VERSION}/SHA256SUMS`,
  installers: [
    inst("macos", "arm64", "dmg", `KeyConnect-${VERSION}-arm64.dmg`, 13_900_000),
    inst("macos", "x64", "dmg", `KeyConnect-${VERSION}-x64.dmg`, 14_200_000),
    inst("windows", "x64", "exe", `KeyConnect-Setup-${VERSION}-x64.exe`, 9_800_000),
    inst("windows", "arm64", "exe", `KeyConnect-Setup-${VERSION}-arm64.exe`, 9_600_000),
    inst("windows", "x64", "zip", `KeyConnect-${VERSION}-x64-portable.zip`, 9_700_000),
    inst("windows", "arm64", "zip", `KeyConnect-${VERSION}-arm64-portable.zip`, 9_500_000),
    inst("linux", "x64", "AppImage", `KeyConnect-${VERSION}-x64.AppImage`, 16_400_000),
    inst("linux", "arm64", "AppImage", `KeyConnect-${VERSION}-arm64.AppImage`, 16_100_000),
    inst("linux", "x64", "deb", `keyconnect_${VERSION}_amd64.deb`, 10_100_000),
    inst("linux", "arm64", "deb", `keyconnect_${VERSION}_arm64.deb`, 9_900_000),
  ] };

const MODELS = ["anthropic/claude-sonnet-4-5", "openai/gpt-5.1", "google/gemini-2.5-pro", "anthropic/claude-haiku-4-5", "kimi/k2"];
const person = (user_id, name) => ({ user_id, name });

// The filters: `models` and `people` narrow every number to their share of the whole.
const PEOPLE = [["u-ben", "Ben Ortiz", 0.46], ["u-ana", "Ana Lima", 0.33], ["u-chen", "Chen Wu", 0.21], ["u-dara", "Dara Kim", 0], ["u-bob", "Bob Test", 0]];
const chosen = (text) => (text ? text.split(",") : null);
const share = (list, text) => list.reduce((n, [id, , part]) => n + (!chosen(text) || chosen(text).includes(id) ? part : 0), 0);
const modelShare = (q) => (q.models ? share(USAGE.map(([m, part]) => [m, 0, part]), q.models) : 1);

// GET /api/web/kpi/usage: sums per model and time, filtered by `models` and `people`; `previous` is the period before.
const USAGE = [["anthropic/claude-sonnet-4-5", 0.42, 17500, 2400, 12000, 0.128, 690, 78, 0.991], ["openai/gpt-5.1", 0.22, 16400, 2500, 9700, 0.132, 820, 92, 0.988], ["google/gemini-2.5-pro", 0.14, 13700, 1700, 6500, 0.077, 760, 110, 0.972],
  ["anthropic/claude-haiku-4-5", 0.11, 10000, 1250, 6600, 0.009, 410, 145, 0.996], ["deepseek/deepseek-chat", 0.05, 9000, 1500, 3000, 0.004, 980, 48, 0.964], ["kimi/k2", 0.04, 5400, 800, 1500, 0.011, 540, 70, 0.981], ["mistral/mistral-large", 0.02, 7000, 900, 0, 0.031, 610, 66, 1]];
function usage(q) {
  const [n, step] = RANGES[q.range] || RANGES["24h"], scale = q.scope === "me" ? 1 : (q.scope === "all" ? 7 : 3) * share(PEOPLE, q.people);
  const wanted = chosen(q.models), rows = USAGE;
  const noise = (i) => { const x = Math.sin(i * 12.9898) * 43758.5453; return x - Math.floor(x); };
  const busy = (t) => { const d = new Date(t * 1000), h = d.getUTCHours() + 1, w = d.getUTCDay(); return (h > 7 && h < 19 ? 1 - Math.abs(h - 13) / 9 : 0.06) * (w === 0 || w === 6 ? 0.2 : 1); };
  const perHour = 46 * scale;
  const day = step >= 86400;
  const series = Object.fromEntries(rows.map(([m, share, inp, out, cache, price], k) => [m, Array.from({ length: n }, (_, i) => {
    const t = END - (n - i) * step, weight = day ? [0.2, 1, 1.1, 1.15, 1, 0.85, 0.2][new Date(t * 1000).getUTCDay()] * 7 : busy(t) * (step / 3600);
    const requests = Math.round(perHour * share * weight * (0.55 + 0.9 * noise(i * 7 + k * 101 + n)));
    return { t: new Date(t * 1000).toISOString(), requests, input: requests * inp, output: requests * out, cache_read: requests * cache, cost: requests * price };
  })]));
  const add = (list) => list.reduce((a, p) => { for (const x of ["requests", "input", "output", "cache_read", "cost"]) a[x] += p[x]; return a; }, { requests: 0, input: 0, output: 0, cache_read: 0, cost: 0 });
  const models = rows.map(([model, , , , , , ttft_p50_ms, speed_p50_tps, success_rate]) => ({ model, ...add(series[model]), ttft_p50_ms, speed_p50_tps, success_rate, estimate: model === "kimi/k2" })).filter((m) => m.requests);
  const drawn = models.filter((m) => !wanted || wanted.includes(m.model)); // `models` lists every one, to tick
  const totals = add(drawn), w = (x) => (totals.requests ? drawn.reduce((a, m) => a + m[x] * m.requests, 0) / totals.requests : null);
  const hours = q.range === "7d" || q.range === "30d" ? Array.from({ length: 7 * 24 }, (_, i) => { const t = END - (168 - i) * 3600; return { t: new Date(t * 1000).toISOString(), requests: Math.round(modelShare(q) * perHour * busy(t) * (q.range === "30d" ? 4 : 1) * (0.5 + noise(i))) }; }) : null;
  return { meta: meta(q), totals: { ...totals, ttft_p50_ms: w("ttft_p50_ms") && Math.round(w("ttft_p50_ms")), success_rate: w("success_rate") },
    previous: { requests: totals.requests * 0.91, input: totals.input * 0.9, output: totals.output * 0.95, cache_read: totals.cache_read * 0.82, cost: totals.cost * 0.89, ttft_p50_ms: 702 },
    sources: Object.fromEntries([["own", 0.71], ["gift", 0.08], ["spare", 0.21]].map(([id, part]) => [id, Object.fromEntries(Object.entries(add(drawn)).map(([k, v]) => [k, v * part]))])),
    hours, series: Object.fromEntries(drawn.map(({ model }) => [model, series[model]])), models };
}

const part = (q, n) => Math.round(n * modelShare(q) * (q.scope === "me" ? 1 : share(PEOPLE, q.people)));
const perfModels = (q) => [
  { model: MODELS[0], ttft_p50_ms: 690, ttft_p95_ms: 2200, latency_p50_ms: 1920, output_speed_p50_tps: 78,
    room: [{ account_id: "a-1", label: "Ana's Claude Max", room: 30, unit: "pct" }, { account_id: "a-2", label: "Ben's Claude Pro", room: 15, unit: "pct" }] },
  { model: MODELS[1], ttft_p50_ms: 820, ttft_p95_ms: 2900, latency_p50_ms: 2310, output_speed_p50_tps: 92, room: [{ account_id: "a-3", label: "Chen's ChatGPT Pro", room: 55, unit: "pct" }] },
  { model: MODELS[2], ttft_p50_ms: 760, ttft_p95_ms: 2400, latency_p50_ms: 1480, output_speed_p50_tps: 110, room: [] },
  { model: MODELS[3], ttft_p50_ms: 410, ttft_p95_ms: 1200, latency_p50_ms: 860, output_speed_p50_tps: 145, room: [{ account_id: "a-1", label: "Ana's Claude Max", room: 30, unit: "pct" }] },
  { model: MODELS[4], ttft_p50_ms: 540, ttft_p95_ms: 1800, latency_p50_ms: 1650, output_speed_p50_tps: 70, room: [] },
  { model: "deepseek/deepseek-chat", ttft_p50_ms: 980, ttft_p95_ms: 3100, latency_p50_ms: 2740, output_speed_p50_tps: 48, room: [] },
].filter((m) => !chosen(q.models) || chosen(q.models).includes(m.model));
const KPI = {
  usage,
  filters: (q) => ({ models: USAGE.map(([m]) => m), people: q.scope === "me" ? [] : PEOPLE.map(([id, name]) => person(id, name)).sort((a, b) => a.name.localeCompare(b.name)) }),
  overview: (q) => ({ meta: meta(q), requests: 1906, success_rate: 0.987, total_tokens: 41_800_000, cache_share: 0.62, cost_usd: 214.6,
    cost_change_pct: 12, ttft_p50_ms: 640, ttft_p95_ms: 2100, requests_over_time: points(q.range, 18, 10), cost_over_time: points(q.range, 2, 1.5, 1),
    top_models: MODELS.map((name, i) => ({ name, value: [812, 433, 291, 240, 130][i] })),
    top_people: q.scope === "me" ? null : [{ name: "Ben Ortiz", value: 88.2 }, { name: "Ana Lima", value: 61.4 }, { name: "Chen Wu", value: 40.1 }] }),
  cost: (q) => ({ meta: meta(q), cost_usd: 214.6, input_tokens: 28_400_000, output_tokens: 3_900_000, cache_read_tokens: 17_700_000, cache_hit_rate: 0.623,
    tokens_by_model: MODELS.slice(0, 4).map((name, i) => ({ name, points: points(q.range, 120e3 / (i + 1), 60e3 / (i + 1), i) })),
    cost_by_provider: [{ name: "Anthropic", value: 106.7 }, { name: "OpenAI", value: 57.2 }, { name: "Google", value: 22.4 }],
    models: MODELS.map((model, i) => ({ model, requests: [812, 433, 291, 240, 130][i], input_tokens: [14.2e6, 7.1e6, 4e6, 2.4e6, 0.7e6][i],
      output_tokens: [1.9e6, 1.1e6, 0.5e6, 0.3e6, 0.1e6][i], cache_read_tokens: [9.8e6, 4.2e6, 1.9e6, 1.6e6, 0.2e6][i], cost_usd: [104.6, 57.2, 22.4, 2.1, 1.4][i], estimate: i === 4 })) }),
  performance: (q) => ({ meta: meta(q), latency_p50_ms: 1840, latency_p95_ms: 5200, ttft_p50_ms: 640, ttft_p95_ms: 2100, output_speed_p50_tps: 84,
    latency_over_time: withP95(points(q.range, 1700, 400), points(q.range, 5200, 900, 1)), ttft_over_time: withP95(points(q.range, 620, 160, 2), points(q.range, 2100, 400, 3)),
    by_model: Object.fromEntries(["latency", "ttft", "speed"].map((id) => [id, Object.fromEntries(perfModels(q).map((m, i) => {
      const base = { latency: m.latency_p50_ms, ttft: m.ttft_p50_ms, speed: m.output_speed_p50_tps }[id];
      return [m.model, points(q.range, base, base * 0.14, i * 1.7)];
    }))])),
    models: perfModels({}) }),
  reliability: (q) => ({ meta: meta(q), success_rate: 0.987, errors: part(q, 41), failover_count: part(q, 37), sticky_rate: 0.934, accounts_in_cooldown: 2,
    errors_over_time: [["provider_quota", 0.4], ["overloaded", 0.2], ["request_error", 0.1]].map(([name, b], i) => ({ name, points: points(q.range, part(q, b * 100) / 100, part(q, b * 200) / 100, i) })),
    sticky_over_time: points(q.range, 0.93, 0.04) }),
  accounts: (q) => ({ meta: meta(q), accounts: [
    { id: "a-1", label: "Ana's Claude Max", provider_name: "Claude", owner: person("u-ana", "Ana Lima"), plan: "subscription_window", status: "active",
      windows: [{ window: "5h", used_pct: 40, reset_at: iso(-90), owner_pct: 20, gifts_pct: 6, group_pct: 6, outside_pct: 8 },
        { window: "7d", used_pct: 32, reset_at: iso(-3000), owner_pct: 20, gifts_pct: 4, group_pct: 8, outside_pct: 0 }],
      spend_7d_usd: null, weekly_budget_usd: null, value_this_month_usd: 412.3, fee_usd: 200 },
    { id: "ga-1", label: "Team Claude", provider_name: "Claude", owner: null, shared_all: false, plan: "subscription_window", status: "active", windows: [], spend_7d_usd: null, weekly_budget_usd: null, value_this_month_usd: 0, fee_usd: null },
    { id: "a-4", label: "Team OpenAI key", provider_name: "OpenAI", owner: person("u-ben", "Ben Ortiz"), plan: "metered", status: "active", windows: [],
      spend_7d_usd: 42.5, weekly_budget_usd: 150, value_this_month_usd: 96.1, fee_usd: null },
  ].filter((a) => (!chosen(q.people) || chosen(q.people).includes(a.owner?.user_id)) && (!chosen(q.models) || chosen(q.models).some((m) => m.startsWith(a.id === "a-1" ? "anthropic/" : "openai/")))) }),
  people: (q) => ({ meta: meta(q), people: [
    { person: person("u-ben", "Ben Ortiz"), requests: 802, tokens: 16_800_000, cost_usd: 88.2, own_accounts: 2, used_from_others_pct: 12, signed_in: true, last_sign_in: iso(7200) },
    { person: person("u-ana", "Ana Lima"), requests: 559, tokens: 11_700_000, cost_usd: 61.4, own_accounts: 1, used_from_others_pct: 30, signed_in: true, last_sign_in: iso(600) },
    { person: person("u-chen", "Chen Wu"), requests: 365, tokens: 7_600_000, cost_usd: 40.1, own_accounts: 1, used_from_others_pct: null, signed_in: true, last_sign_in: iso(86400) },
    { person: person("u-dara", "Dara Kim"), requests: 0, tokens: 0, cost_usd: 0, own_accounts: 1, used_from_others_pct: 0, signed_in: true, last_sign_in: iso(864000) },
    { person: person("u-bob", "Bob Test"), requests: 0, tokens: 0, cost_usd: 0, own_accounts: 0, used_from_others_pct: 0, signed_in: false, last_sign_in: null },
  ].filter((p) => !chosen(q.people) || chosen(q.people).includes(p.person.user_id))
    .map((p) => ({ ...p, requests: Math.round(p.requests * modelShare(q)), tokens: Math.round(p.tokens * modelShare(q)), cost_usd: p.cost_usd * modelShare(q) })) }),
};

export const INSIGHT = { fetched_at: iso(120), attribution: "Data from Artificial Analysis", attribution_url: "https://artificialanalysis.ai",
  models: [{ model: MODELS[0], intelligence_index: 63, median_speed_tps: 71, median_ttft_s: 1.9, price_input_per_mtok: 3, price_output_per_mtok: 15 },
    { model: MODELS[1], intelligence_index: 68, median_speed_tps: 95, median_ttft_s: 2.4, price_input_per_mtok: 1.25, price_output_per_mtok: 10 },
    { model: MODELS[2], intelligence_index: 60, median_speed_tps: 124, median_ttft_s: 1.4, price_input_per_mtok: 1.25, price_output_per_mtok: 10 },
    { model: MODELS[3], intelligence_index: 55, median_speed_tps: 160, median_ttft_s: 0.6, price_input_per_mtok: 1, price_output_per_mtok: 5 }] };

const json = (status, body) => ({ status, body });
const err = (status, type, message) => json(status, { error: { type, message, code: status } });

/** Returns { handle(method, url, body) -> {status, body}, state }. `overrides[key]` = response body or (query) => {status, body}. */
export function createMock(overrides = {}) {
  const state = {
    me: { ...ME, ...(overrides.me || {}) },
    devices: overrides.devices || [{ id: "d-1", label: "work-laptop", app_version: "0.9.0", created_at: iso(20000), last_seen_at: iso(120) }],
    access: overrides.access || { base_url: "https://keyconnect.example.com/v1", key_prefix: "sk-kc-", chat_completions_families: [], has_models: true },
    keys: overrides.keys || [
      { id: "k-1", name: "laptop", prefix: "sk-kc-7Hq2", status: "active", models: "All models of your group", created_at: iso(40000), last_used_at: iso(12) },
      { id: "k-2", name: "ci", prefix: "sk-kc-Pz81", status: "active", models: "All models of your group", created_at: iso(30000), last_used_at: iso(180) },
      { id: "k-3", name: "old-desktop", prefix: "sk-kc-a0Lm", status: "revoked", models: "All models of your group", created_at: iso(90000), last_used_at: iso(20000) },
    ],
    // device sign-in: one pending tool sign-in with user code WDJB-MJHT (server: only its hash is stored)
    device: overrides.device || { code: "WDJBMJHT", client: "pi", device: "work-laptop", name: "pi on work-laptop", started_at: iso(2), ip: "203.0.113.7", status: "pending" },
    deviceAnswers: [],
    calls: [],
    group: groupState(overrides),
    signedOut: !!overrides.signedOut, // the join page opened without a session: /api/web/me answers 401
  };
  const pick = (key, q, fallback) => {
    const o = overrides[key];
    if (typeof o === "function") { const r = o(q); return r?.then ? r.then((x) => x ?? fallback()) : r ?? fallback(); }
    return o !== undefined && key !== "me" && key !== "devices" && key !== "access" && key !== "keys" ? json(200, o) : fallback();
  };
  const deviceCode = (raw) => String(raw || "").toUpperCase().replace(/[^BCDFGHJKLMNPQRSTVWXZ]/g, "");
  const deviceMissing = () => err(404, "keyconnect_not_found", "This code is not valid. Check the code in your tool, or start the sign-in again there.");
  function handle(method, url, body, headers = {}) {
    const u = new URL(url, "http://kc.local");
    const q = Object.fromEntries(u.searchParams);
    const p = u.pathname;
    state.calls.push(`${method} ${p}${u.search}`);
    if (method === "GET" && p === "/api/web/me") return state.signedOut ? err(401, "keyconnect_unauthenticated", "Please sign in") : pick("me", q, () => json(200, state.me));
    const route = overrides[`${method} ${p}`]; // e.g. "PUT /api/web/group/settings": (body, state) => {status, body}
    if (typeof route === "function") { const r = route(body, state); if (r) return r; }
    const g = handleGroup(state.group, state.signedOut ? null : state.me, method, p, body);
    if (g !== undefined) return g;
    if (method === "GET" && p === "/api/web/devices") return json(200, state.devices);
    if (method === "DELETE" && p.startsWith("/api/web/devices/")) {
      const id = decodeURIComponent(p.split("/").pop());
      if (!state.devices.some((d) => d.id === id)) return err(404, "keyconnect_not_found", "No such device");
      state.devices = state.devices.filter((d) => d.id !== id);
      return json(204, null);
    }
    if (method === "GET" && p === "/api/web/access") return json(200, state.access);
    if (method === "GET" && p === "/api/web/keys") return json(200, state.keys);
    if (method === "POST" && p === "/api/web/keys") return pick("createKey", body, () => {
      // names are unique per user among listed (non-revoked) keys, case-insensitive (server: 409 keyconnect_conflict)
      if (state.keys.some((k) => k.status !== "revoked" && k.name.toLowerCase() === body.name.toLowerCase())) {
        return err(409, "keyconnect_conflict", `You already have a key named ${body.name}`);
      }
      const k = { id: `k-${state.keys.length + 1}`, name: body.name, prefix: "sk-kc-N3w9", status: "active", models: "All models of your group", created_at: iso(0), last_used_at: null };
      state.keys = [k, ...state.keys];
      return json(201, { ...k, secret: "sk-kc-N3w9xTqL2vR8mZ4pB7cY1dF6" });
    });
    if (method === "DELETE" && p.startsWith("/api/web/keys/")) {
      const o = overrides.revokeKey; if (o) return o(q);
      const id = decodeURIComponent(p.split("/").pop());
      state.keys = state.keys.filter((k) => k.id !== id); // revoke deletes the key; it leaves the list
      return json(204, null);
    }
    if (method === "GET" && p === "/api/web/downloads") return pick("downloads", q, () => json(200, DOWNLOADS));
    if (method === "GET" && p === "/api/web/kpi/model-insight") return pick("model-insight", q, () => json(200, INSIGHT));
    const tab = p.match(/^\/api\/web\/kpi\/(\w+)$/)?.[1];
    if (method === "GET" && tab && KPI[tab]) {
      if (q.scope === "all" && !state.me.is_admin) return err(403, "keyconnect_forbidden", "Admins only");
      if (q.scope !== "all" && state.me.group_state === "many") return err(403, "keyconnect_group_required", "You need an invite to join KeyConnect. Ask a group admin for an invite link.");
      if (q.scope !== "all" && state.me.group_state === "none") return json(200, { ...KPI[tab](q), meta: { ...meta(q), no_group: true } });
      return pick(tab, q, () => json(200, KPI[tab](q)));
    }
    if (method === "POST" && p === "/api/web/device/lookup") return pick("deviceLookup", body, () => {
      const d = state.device;
      if (d.status !== "pending" || deviceCode(body.user_code) !== d.code) return deviceMissing();
      return json(200, { client: d.client, device: d.device, name: d.name, started_at: d.started_at, ip: d.ip });
    });
    const answer = p.match(/^\/api\/web\/device\/(approve|deny)$/)?.[1];
    if (method === "POST" && answer) {
      const d = state.device;
      if (d.status !== "pending" || deviceCode(body.user_code) !== d.code) return deviceMissing();
      d.status = answer === "approve" ? "approved" : "denied";
      state.deviceAnswers.push({ path: answer, user_code: body.user_code, csrf: headers["X-CSRF-Token"] });
      return json(204, null);
    }
    if (method === "POST" && p === "/api/web/auth/logout") return json(200, { end_session_url: "/auth/realms/keyconnect/protocol/openid-connect/logout" });
    return err(404, "keyconnect_not_found", "Not found");
  }
  return { handle, state };
}

/** vitest: replaces globalThis.fetch with the mock; returns the mock. */
export function installFetchMock(overrides) {
  const mock = createMock(overrides);
  globalThis.fetch = async (url, init = {}) => {
    const { status, body } = await mock.handle(init.method || "GET", String(url), init.body ? JSON.parse(init.body) : undefined, init.headers || {});
    return new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  };
  return mock;
}
