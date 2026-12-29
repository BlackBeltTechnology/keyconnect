// Metrics: six tabs over the KPI API (/api/web/kpi/*). Members see themselves or their own group; admins can also
// see all groups. Every tab shares one header (scope, time range, Refresh). Ported from mockups/web/js/views/metrics.js.
import { html } from "../lib/html.js";
import { chart, barList } from "../lib/charts.js";
import * as f from "../lib/format.js";
import { asksNote, button, panel, statPanel, table, segmented, select, pageHead, timeRange, emptyState, errorState, skeletonPanels, avatar, status, badge, updatedNote } from "../components/ui.js";
import { api } from "../api/client.js";
import { state, load } from "../app.js";
import { splitBar } from "./accounts.js";

/** Effective scope: the one picked, first the address's `?scope=` (the plugin's Usage link). Members can never leave
 * their own group; "all" is admin-only. */
export const scopeOf = () => {
  const asked = new URLSearchParams(location.search).get("scope");
  const s = (state.ui.metricsScope ||= ["group", "all"].includes(asked) ? asked : "me");
  return s === "all" && state.me && !state.me.is_admin ? "group" : s;
};
const groupName = () => state.me.group?.name;
const groupFilter = () => state.ui.metricsGroup || "all";
const groupLabel = (id) => (state.me.groups || []).find((g) => g.id === id)?.name || id;
const who = () => ({ me: "your", group: `${groupName() || "your group"}'s`, all: groupFilter() === "all" ? "every group's" : `${groupLabel(groupFilter())}'s` }[scopeOf()]);

export const query = () => {
  const scope = scopeOf();
  return { scope, range: state.range, group_id: scope === "all" && groupFilter() !== "all" ? groupFilter() : null };
};

/** Route entry for one tab: view + loader. Performance also reads model insight; People needs a group scope. */
export const page = (tab) => ({
  view: (ctx) => VIEWS[tab](ctx),
  load: async (signal) => {
    // the first load runs beside /me: ask who this is before asking for every group's numbers
    if (scopeOf() === "all" && !state.me && !(await api.me()).is_admin) state.ui.metricsScope = "group";
    if (tab === "people" && scopeOf() === "me") return null;
    if (tab !== "performance") return api.kpi(tab, query(), signal);
    const [kpi, insight] = await Promise.all([api.kpi(tab, query(), signal), api.modelInsight(signal).catch(() => null)]);
    return { ...kpi, insight };
  },
});

function head(title, desc) {
  const s = scopeOf(), me = state.me;
  const scopes = [{ id: "me", label: "Me" }, { id: "group", label: groupName() ? `My group (${groupName()})` : "My group" }, ...(me.is_admin ? [{ id: "all", label: "All groups" }] : [])];
  return html`${pageHead({ title, desc, actions: html`${timeRange(state.range)}${updatedNote(state.page)}${button({ icon: "refresh", variant: "ghost", title: "Refresh", action: "refresh" })}` })}
    <div class="row wrap mb-4 gap-3">
      ${segmented(scopes, s, "metrics-scope", "Whose usage")}
      ${s === "all" ? html`<div class="w-group">${select({ id: "m-group", label: "Group", options: [["all", "All groups"], ...(me.groups || []).map((g) => [g.id, g.name])], value: groupFilter() })}</div>` : ""}
      <span class="grow"></span>
      <span class="faint text-xs">${me.is_admin ? "Admins can see every group." : `You can see only ${groupName()}.`}</span>
    </div>`;
}
const empty = () => panel({ body: emptyState({ icon: "chart-line", title: "No requests in this time range", body: "Send a request through KeyConnect from any tool, or pick a longer time range.", action: button({ label: "Show last 30 days", action: "range", attrs: 'data-value="30d"' }) }) });
const noGroup = () => panel({ body: emptyState({ icon: "users", title: "You have no group", body: "An administrator adds you to a group in Keycloak. You can still choose All groups." }) });
const noMembers = () => panel({ body: emptyState({ icon: "users", title: "No one in this group yet", body: "An administrator adds people to the group in Keycloak." }) });
const manyGroups = () => panel({ body: emptyState({ icon: "users", title: "You need an invite to join KeyConnect", body: "Ask a group admin for an invite link. You can still choose All groups." }) });

/** Shared loading, error, "no group" and empty handling; `isEmpty(data)` decides the empty state (`emptyView`, default "No requests"). */
const tabView = (title, desc, isEmpty, body, emptyView = empty) => ({ page }) => {
  const h = head(title, typeof desc === "function" ? desc() : desc);
  if (page.status === "loading") return html`${h}${skeletonPanels()}`;
  if (page.status === "error") return html`${h}${page.error?.code === "keyconnect_group_required" ? manyGroups() : panel({ body: errorState({}) })}`;
  const d = page.data;
  if (d?.meta?.no_group) return html`${h}${noGroup()}`;
  if (d && isEmpty(d)) return html`${h}${emptyView()}`;
  return html`${h}${body(d)}`;
};

const dash = "-";
const num = (v, fmt) => (v == null ? dash : fmt(v));
const xs = (pts) => pts.map((p) => Date.parse(p.t) / 1000);
const vs = (pts, k = "v") => pts.map((p) => p[k] ?? null);
/** Latency or first token over time: p50 and p95 (dashed) on one seconds/ms axis. */
const pctChart = (pts) => chart({ kind: "line", x: xs(pts), unit: "ms", series: [{ label: "p50", data: vs(pts) }, { label: "p95", data: vs(pts, "p95"), dash: true }] });
const tok = (n) => (n >= 1e6 ? [(n / 1e6).toFixed(1), "M"] : n >= 1e3 ? [(n / 1e3).toFixed(1), "k"] : [String(n), ""]);
const msParts = (v) => (v == null ? [dash, ""] : f.ms(v).split(" "));
const pct1 = (r) => (r == null ? dash : (r * 100).toFixed(1));

/* ---------------- overview ---------------- */
const overview = tabView("Overview", () => `A summary of ${who()} AI usage.`, (d) => d.requests === 0, (d) => {
  const [tv, tu] = tok(d.total_tokens);
  return html`<div class="stack">
    <div class="grid grid-4">
      ${statPanel({ label: "Requests", value: f.int(d.requests), delta: d.success_rate == null ? "" : `${pct1(d.success_rate)}% succeeded`, deltaTone: "ok" })}
      ${statPanel({ label: "Tokens", value: tv, unit: tu, sub: d.cache_share == null ? "" : `${Math.round(d.cache_share * 100)}% from prompt cache` })}
      ${statPanel({ label: "Cost at list price", value: f.usd(d.cost_usd), delta: d.cost_change_pct == null ? `${dash} vs previous period` : `${d.cost_change_pct >= 0 ? "+" : ""}${Math.round(d.cost_change_pct)}% vs previous period` })}
      ${statPanel({ label: "Time to first token, p50", value: num(d.ttft_p50_ms, Math.round), unit: d.ttft_p50_ms == null ? "" : "ms", sub: d.ttft_p95_ms == null ? "" : `p95 ${f.ms(d.ttft_p95_ms)}` })}
    </div>
    <div class="grid grid-3">
      ${panel({ title: "Requests and cost", sub: `Last ${state.range}`, span: "span-2", body: chart({ kind: "area", x: xs(d.requests_over_time), height: 240, unit: "count",
        series: [{ label: "Requests", data: vs(d.requests_over_time) }, { label: "Cost (USD)", unit: "usd", data: vs(d.cost_over_time) }] }) })}
      ${panel({ title: "Top models", sub: "By requests", body: barList(d.top_models.map((r) => ({ label: r.name, value: r.value })), { fmt: f.int }) })}
    </div>
    ${scopeOf() === "me" || !d.top_people ? "" : panel({ title: "Top people", sub: "By cost", body: barList(d.top_people.map((r) => ({ label: r.name, value: r.value })), { fmt: f.usd }) })}
  </div>`;
});

/* ---------------- cost and tokens ---------------- */
const cost = tabView("Cost and tokens", () => `What ${who()} requests consumed, at provider list price. Subscription use costs nothing extra but is counted at list price to compare value.`,
  (d) => !d.models.length, (d) => html`<div class="stack">
    <div class="grid grid-4">
      ${[["Cost", f.usd(d.cost_usd), ""], ["Input tokens", ...tok(d.input_tokens)], ["Output tokens", ...tok(d.output_tokens)], ["Cache hit rate", pct1(d.cache_hit_rate), d.cache_hit_rate == null ? "" : "%"]].map(([label, value, unit]) => statPanel({ label, value, unit }))}
    </div>
    <div class="grid grid-2">
      ${panel({ title: "Tokens by model", sub: "Stacked, input + output", body: chart({ kind: "stacked", x: xs(d.tokens_by_model[0]?.points || []), unit: "tokens",
        series: d.tokens_by_model.map((s) => ({ label: s.name, data: vs(s.points) })) }) })}
      ${panel({ title: "Cost by provider", sub: "USD at list price", body: barList(d.cost_by_provider.map((r) => ({ label: r.name, value: r.value })), { fmt: f.usd }) })}
    </div>
    ${panel({ title: "By model", flush: true, body: table({ caption: "Cost and tokens by model", columns: [
      { label: "Model", render: (r) => html`<span class="mono">${r.model}</span>` }, { label: "Requests", align: "right", render: (r) => html`<span class="num">${f.int(r.requests)}</span>` },
      { label: "Input", align: "right", render: (r) => html`<span class="num">${f.tokens(r.input_tokens)}</span>` }, { label: "Output", align: "right", render: (r) => html`<span class="num">${f.tokens(r.output_tokens)}</span>` },
      { label: "Cache read", align: "right", render: (r) => html`<span class="num">${f.tokens(r.cache_read_tokens)}</span>` },
      { label: "Cost", align: "right", render: (r) => html`<span class="num">${f.usd(r.cost_usd)}</span>${r.estimate ? html`<div class="faint text-xs">estimate</div>` : ""}` }],
      rows: d.models }) })}
  </div>`);

/* ---------------- performance (with model insight) ---------------- */
const roomText = (r) => (r.unit === "usd" ? `${f.usd(r.room)}` : r.unit === "slot" ? `${r.room} slots` : `${Math.round(r.room)}%`);
const performance = tabView("Performance", () => `How fast ${who()} requests were answered, end to end and to the first token.`, (d) => !d.models.length, (d) => {
  const insight = Object.fromEntries((d.insight?.models || []).map((m) => [m.model, m]));
  const ins = (r, fn) => (insight[r.model] ? fn(insight[r.model]) : html`<span class="faint">No data</span>`);
  return html`<div class="stack">
    <div class="grid grid-4">
      ${[["Latency p50", d.latency_p50_ms], ["Latency p95", d.latency_p95_ms], ["First token p50", d.ttft_p50_ms]].map(([label, v]) => { const [value, unit] = msParts(v); return statPanel({ label, value, unit }); })}
      ${statPanel({ label: "Output speed p50", value: num(d.output_speed_p50_tps, Math.round), unit: d.output_speed_p50_tps == null ? "" : "tok/s" })}
    </div>
    <div class="grid grid-2">
      ${panel({ title: "Latency", sub: "End to end, all models", body: pctChart(d.latency_over_time) })}
      ${panel({ title: "Time to first token", sub: "Until the first token, all models", body: pctChart(d.ttft_over_time) })}
    </div>
    ${panel({ title: "By model", flush: true, body: table({ caption: "Performance by model", columns: [
      { label: "Model", render: (r) => html`<span class="mono nowrap">${r.model}</span>` },
      { label: "First token p50", align: "right", render: (r) => html`<span class="num">${num(r.ttft_p50_ms, f.ms)}</span>` },
      { label: "First token p95", align: "right", render: (r) => html`<span class="num">${num(r.ttft_p95_ms, f.ms)}</span>` },
      { label: "Latency p50", align: "right", render: (r) => html`<span class="num">${num(r.latency_p50_ms, f.ms)}</span>` },
      { label: "Output speed", align: "right", render: (r) => html`<span class="num">${num(r.output_speed_p50_tps, (v) => `${Math.round(v)} tok/s`)}</span>` },
      { label: "Model insight", render: (r) => ins(r, (m) => html`<div class="cell-main"><span>Intelligence index <b class="num">${num(m.intelligence_index, (v) => v.toFixed(0))}</b></span>
        <small>${num(m.median_speed_tps, (v) => `${Math.round(v)} tok/s`)}, first token ${num(m.median_ttft_s, (v) => `${v.toFixed(2)} s`)}, ${num(m.price_input_per_mtok, f.usd)} / ${num(m.price_output_per_mtok, f.usd)} per 1M tokens</small></div>`) },
      { label: "Your room", render: (r) => (r.room.length ? html`<div class="cell-main">${r.room.map((x) => html`<small class="nowrap">${x.label}: <b class="num">${roomText(x)}</b></small>`)}</div>` : html`<span class="faint">No account</span>`) }],
      rows: d.models }), foot: d.insight ? html`<span class="faint text-xs">Model insight: <a href="${d.insight.attribution_url}" target="_blank" rel="noopener noreferrer">${d.insight.attribution}</a></span>` : "" })}
  </div>`;
});

/* ---------------- reliability ---------------- */
const ERROR_CLASS = { provider_quota: "quota (429)", keyconnect_no_room: "no room", key_limit: "key limit", overloaded: "overloaded", request_error: "request (4xx)" };
const reliability = tabView("Reliability", () => `Errors, failovers and sticky routing for ${who()} requests.`, (d) => d.success_rate == null && d.errors === 0, (d) => html`<div class="stack">
    <div class="grid grid-4">
      ${statPanel({ label: "Success rate", value: pct1(d.success_rate), unit: d.success_rate == null ? "" : "%", deltaTone: "ok", delta: "Target 99%" })}
      ${statPanel({ label: "Errors", value: f.int(d.errors), sub: d.failover_count == null ? "" : `${f.int(d.failover_count)} failed over before reaching the tool` })}
      ${statPanel({ label: "Sticky hit rate", value: pct1(d.sticky_rate), unit: d.sticky_rate == null ? "" : "%", sub: "Prompt cache stays warm" })}
      ${statPanel({ label: "Cooldowns", value: f.int(d.accounts_in_cooldown), sub: "Accounts paused after a 429" })}
    </div>
    <div class="grid grid-2">
      ${panel({ title: "Errors by class", sub: d.failover_count == null ? "" : `Failed over before reaching you: ${d.failover_count} of ${d.errors}`,
        body: chart({ kind: "stacked", x: xs(d.errors_over_time[0]?.points || []), unit: "count",
          series: d.errors_over_time.map((s) => ({ label: ERROR_CLASS[s.name] || s.name, data: vs(s.points) })) }) })}
      ${panel({ title: "Sticky routing", sub: "Share of requests that kept their account",
        body: chart({ kind: "area", x: xs(d.sticky_over_time || []), unit: "pct", series: [{ label: "hit rate", data: (d.sticky_over_time || []).map((p) => (p.v == null ? null : p.v * 100)) }] }) })}
    </div>
  </div>`);

/* ---------------- accounts (quota) ---------------- */
const accountsView = tabView("Accounts", () => `Quota use on ${who()} accounts: who used each window and how much is left.`, (d) => !d.accounts.length, (d) => html`<div class="stack">${asksNote(state.me.open_asks)}${panel({ flush: true, body: table({ caption: "Quota by account", columns: [
    { label: "Account", render: (a) => html`<div class="cell-main"><span>${a.label}</span><small>${[a.provider_name, a.owner.name].filter(Boolean).join(" · ")}</small></div>` },
    { label: "Usage", render: (a) => html`<div class="stack gap-3 min-w-bar">${a.windows.length ? a.windows.map((w) => splitBar(a, w, { compact: true, meId: state.me.user_id }))
      : html`<span class="muted text-sm">${a.spend_7d_usd == null ? dash : `${f.usd(a.spend_7d_usd)}${a.weekly_budget_usd == null ? "" : ` of ${f.usd(a.weekly_budget_usd)}`} this week`}</span>`}</div>` },
    { label: "Value this month", align: "right", render: (a) => html`<span class="num">${f.usd(a.value_this_month_usd)}</span>${a.fee_usd == null ? "" : html`<div class="faint text-xs">for ${f.usd(a.fee_usd)} fee</div>`}` },
    { label: "Status", render: (a) => status(a.status) }], rows: d.accounts }) })}</div>`);

/* ---------------- people ---------------- */
const people = ({ page }) => {
  if (scopeOf() === "me") {
    return html`${head("People", `Usage per person in ${groupName() || "your group"}.`)}${panel({ body: emptyState({ icon: "users", title: "Switch to your group", body: "People compares everyone in a group. Choose My group above.", action: button({ label: "Show my group", action: "metrics-scope", attrs: 'data-value="group"' }) }) })}`;
  }
  // Every member is listed; a member without requests gets one muted note instead of a row of zeros.
  const used = (u, cell) => (u.requests ? cell() : "");
  return tabView("People", () => `Usage per person in ${scopeOf() === "all" ? who().replace("'s", "") : groupName()}.`, (d) => !d.people.length, (d) => panel({ flush: true, body: table({ caption: "Usage by person", columns: [
    { label: "Person", render: (u) => html`<div class="row">${avatar(u.person.name, true)}<div class="cell-main"><span>${u.person.name}${u.person.user_id === state.me.user_id ? " (you)" : ""}</span></div>${u.signed_in === false ? badge("Not signed in yet", "outline") : ""}</div>` },
    { label: "Requests", align: "right", render: (u) => (u.requests ? html`<span class="num">${f.int(u.requests)}</span>` : html`<span class="muted text-sm nowrap">No requests in this range</span>`) },
    { label: "Tokens", align: "right", render: (u) => used(u, () => html`<span class="num">${f.tokens(u.tokens)}</span>`) },
    { label: "Cost", align: "right", render: (u) => used(u, () => html`<span class="num">${f.usd(u.cost_usd)}</span>`) },
    { label: "Own accounts", align: "right", render: (u) => html`<span class="num">${u.own_accounts}</span>` },
    { label: "Used from others", align: "right", render: (u) => used(u, () => html`<span class="num">${num(u.used_from_others_pct, (v) => f.pct(v, 0))}</span>`) }],
    rows: d.people }) }), noMembers)({ page });
};

const VIEWS = { overview, cost, performance, reliability, accounts: accountsView, people };

export const actions = {
  "metrics-scope": (el) => { state.ui.metricsScope = el.dataset.value; load(); },
  "metrics-group": (el) => { state.ui.metricsGroup = el.value; load(); },
};
