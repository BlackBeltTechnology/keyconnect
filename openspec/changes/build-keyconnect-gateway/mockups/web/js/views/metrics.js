// Metrics: signed-in users only. Members see themselves or their own group; admins can also see all groups.
// Six pages share one header (scope, time range, filters) so every tab reads the same way.
import { html } from "../lib/html.js";
import { chart, barList } from "../lib/charts.js";
import * as f from "../lib/format.js";
import { alert, button, panel, statPanel, table, segmented, select, pageHead, timeRange, emptyState, providerLogo, avatar, status } from "../components/ui.js";
import { me, users, accounts, groups, groupOf, providers, series, timeAxis } from "../data/mock.js";
import { state, render } from "../app.js";
import { splitBar } from "./accounts.js";
import { myCapacity } from "./user.js";

const RANGES = { "1h": [60, 60], "24h": [96, 900], "7d": [168, 3600], "30d": [120, 21600] };
const axis = () => { const [n, step] = RANGES[state.range]; return { n, step, x: timeAxis(n, step) }; };

/** Effective scope. Members can never leave their own group; "all" is admin-only. */
export const scopeOf = () => {
  const s = state.ui.metricsScope || "me";
  return s === "all" && state.role !== "admin" ? "group" : s;
};
const groupFilter = () => (scopeOf() === "all" ? state.ui.metricsGroup || "all" : me.group);
const inScope = (userId) => { const s = scopeOf(); if (s === "me") return userId === me.id; const g = groupFilter(); return g === "all" || groupOf(userId) === g; };
const scopeUsers = () => users.filter((u) => inScope(u.id));
const scopeAccounts = () => {
  const s = scopeOf();
  if (s === "me") return accounts.filter((a) => groupOf(a.owner) === me.group && (a.owner === me.id || myCapacity(a).pct > 0));
  return accounts.filter((a) => inScope(a.owner));
};
const factor = () => ({ me: 1, group: 2.4, all: 4.3 }[scopeOf()] * (groupFilter() === "all" || scopeOf() !== "all" ? 1 : 0.45));
const who = () => ({ me: "your", group: `${me.group}'s`, all: groupFilter() === "all" ? "every group's" : `${groupFilter()}'s` }[scopeOf()]);

function head(title, desc) {
  const s = scopeOf();
  const scopes = [{ id: "me", label: "Me" }, { id: "group", label: `My group (${me.group})` }, ...(state.role === "admin" ? [{ id: "all", label: "All groups" }] : [])];
  return html`${pageHead({ title, desc, actions: html`${timeRange(state.range)}${button({ icon: "refresh", variant: "ghost", title: "Refresh" })}${button({ label: "Open full metrics", icon: "external-link" })}` })}
    <div class="row wrap" style="margin-bottom:var(--space-4);gap:var(--space-3)">
      ${segmented(scopes, s, "metrics-scope", "Whose usage")}
      ${s === "all" ? html`<div style="width:190px">${select({ id: "m-group", label: "Group", options: [["all", "All groups"], ...groups.map((g) => [g.id, g.name])], value: groupFilter() })}</div>` : ""}
      <span class="grow"></span>
      <span class="faint" style="font-size:var(--text-xs)">${state.role === "admin" ? "Admins can see every group." : `You can see only ${me.group}.`}</span>
    </div>`;
}
const empty = () => panel({ body: emptyState({ icon: "chart-line", title: "No requests in this time range", body: "Send a request through KeyConnect from any tool, or pick a longer time range.", action: button({ label: "Show last 30 days", action: "range", attrs: 'data-value="30d"' }) }) });

/* ---------------- overview ---------------- */
export function overview({ empty: isEmpty }) {
  const { x, n } = axis(); const k = factor();
  const h = head("Overview", `A summary of ${who()} AI usage.`);
  const nudge = state.ui.appNudge === "off" ? "" : alert({ tone: "info", title: "Get the desktop app", body: "Connect your accounts, ask for a share and answer requests from the KeyConnect app for macOS, Windows or Linux.",
    actions: html`${button({ label: "Download", icon: "download", size: "sm", variant: "primary", href: "#/download" })}${button({ label: "Not now", size: "sm", variant: "ghost", action: "app-nudge-off" })}` });
  if (isEmpty) return html`${h}${nudge}${empty()}`;
  return html`${h}<div class="stack">${nudge}
    <div class="grid grid-4">
      ${statPanel({ label: "Requests", value: f.int(1906 * k), delta: "98.7% succeeded", deltaTone: "ok" })}
      ${statPanel({ label: "Tokens", value: (41.8 * k).toFixed(1), unit: "M", sub: "62% from prompt cache" })}
      ${statPanel({ label: "Cost at list price", value: f.usd(214.6 * k), delta: "+12% vs previous period" })}
      ${statPanel({ label: "Time to first token, p50", value: "640", unit: "ms", sub: "p95 2.1 s" })}
    </div>
    <div class="grid grid-3">
      ${panel({ title: "Requests and cost", sub: `Last ${state.range}`, span: "span-2", body: chart({ kind: "area", x, height: 240, fmt: (v) => v.toFixed(0),
        series: [{ label: "Requests", data: series(n, 0, 18 * k, 10 * k, 0, 42 * k) }, { label: "Cost (USD x10)", data: series(n, 0, 6 * k, 5 * k, 0, 16 * k) }] }) })}
      ${panel({ title: "Top models", sub: "By requests", body: barList([["claude-sonnet-5-5", 812], ["gpt-6.1-sol", 433], ["gemini-4-hydrogen", 291], ["claude-haiku-5-5", 240], ["glm-5.3", 130]].map(([label, v]) => ({ label, value: Math.round(v * k) })), { fmt: f.int }) })}
    </div>
    ${scopeOf() === "me" ? "" : panel({ title: "Top people", sub: "By cost", body: barList(scopeUsers().slice(0, 6).map((u) => ({ label: u.name, value: u.spend7d })).sort((a, b) => b.value - a.value), { fmt: f.usd }) })}
  </div>`;
}

/* ---------------- cost and tokens ---------------- */
export function cost({ empty: isEmpty }) {
  const { x, n } = axis(); const k = factor();
  const h = head("Cost and tokens", `What ${who()} requests consumed, at provider list price. Subscription use costs nothing extra but is counted at list price to compare value.`);
  if (isEmpty) return html`${h}${empty()}`;
  return html`${h}<div class="stack">
    <div class="grid grid-4">
      ${[["Cost", f.usd(214.6 * k), ""], ["Input tokens", (28.4 * k).toFixed(1), "M"], ["Output tokens", (3.9 * k).toFixed(1), "M"], ["Cache hit rate", "62.3", "%"]].map(([label, value, unit]) => statPanel({ label, value, unit }))}
    </div>
    <div class="grid grid-2">
      ${panel({ title: "Tokens by model", sub: "Stacked, input + output", body: chart({ kind: "stacked", x, fmt: f.tokens, series: [
        { label: "claude-sonnet-5-5", data: series(n, 0, 120e3 * k, 60e3 * k, 0, 300e3 * k) }, { label: "gpt-6.1-sol", data: series(n, 0, 60e3 * k, 40e3 * k, 0, 160e3 * k) },
        { label: "gemini-4-hydrogen", data: series(n, 0, 40e3 * k, 20e3 * k, 0, 90e3 * k) }, { label: "claude-haiku-5-5", data: series(n, 0, 30e3 * k, 20e3 * k, 0, 40e3 * k) }] }) })}
      ${panel({ title: "Cost by provider", sub: "USD at list price", body: chart({ kind: "bars", x: x.filter((_, i) => i % 4 === 0), fmt: (v) => `$${v.toFixed(1)}`, series: [
        { label: "Anthropic", data: series(Math.ceil(n / 4), 0, 3 * k, 2 * k, 0, 6 * k) }, { label: "ChatGPT (Codex)", data: series(Math.ceil(n / 4), 0, 1.5 * k, 1 * k, 0, 3 * k) }] }) })}
    </div>
    ${panel({ title: "By model", flush: true, body: table({ caption: "Cost and tokens by model", columns: [
      { label: "Model", render: (r) => html`<span class="mono">${r.m}</span>` }, { label: "Requests", align: "right", render: (r) => html`<span class="num">${f.int(r.req * k)}</span>` },
      { label: "Input", align: "right", render: (r) => html`<span class="num">${f.tokens(r.in * k)}</span>` }, { label: "Output", align: "right", render: (r) => html`<span class="num">${f.tokens(r.out * k)}</span>` },
      { label: "Cache read", align: "right", render: (r) => html`<span class="num">${f.tokens(r.cache * k)}</span>` }, { label: "Cost", align: "right", render: (r) => html`<span class="num">${f.usd(r.cost * k)}</span>` }],
      rows: [{ m: "claude-sonnet-5-5", req: 812, in: 14.2e6, out: 1.9e6, cache: 9.8e6, cost: 104.6 }, { m: "gpt-6.1-sol", req: 433, in: 7.1e6, out: 1.1e6, cache: 4.2e6, cost: 57.2 },
        { m: "gemini-4-hydrogen", req: 291, in: 4.0e6, out: 0.5e6, cache: 1.9e6, cost: 22.4 }, { m: "claude-haiku-5-5", req: 240, in: 2.4e6, out: 0.3e6, cache: 1.6e6, cost: 2.1 },
        { m: "glm-5.3", req: 130, in: 0.7e6, out: 0.1e6, cache: 0.2e6, cost: 1.4 }] }) })}
  </div>`;
}

/* ---------------- performance ---------------- */
export function performance({ empty: isEmpty }) {
  const { x, n } = axis();
  const h = head("Performance", `How fast ${who()} requests were answered, end to end and to the first token.`);
  if (isEmpty) return html`${h}${empty()}`;
  return html`${h}<div class="stack">
    <div class="grid grid-4">
      ${[["Latency p50", "1.84", "s"], ["Latency p95", "5.2", "s"], ["First token p50", "640", "ms"], ["Output speed p50", "84", "tok/s"]].map(([label, value, unit]) => statPanel({ label, value, unit }))}
    </div>
    <div class="grid grid-2">
      ${panel({ title: "Latency", sub: "End to end, all models", body: chart({ kind: "line", x, fmt: f.ms, series: [{ label: "p50", data: series(n, 0, 1700, 400) }, { label: "p95", data: series(n, 0, 5200, 1200), dash: true }] }) })}
      ${panel({ title: "Time to first token", body: chart({ kind: "line", x, fmt: f.ms, series: [{ label: "p50", data: series(n, 0, 620, 160) }, { label: "p95", data: series(n, 0, 2100, 500), dash: true }] }) })}
    </div>
    ${panel({ title: "By model", flush: true, body: table({ caption: "Performance by model", columns: [
      { label: "Model", render: (r) => html`<span class="mono">${r[0]}</span>` }, { label: "First token p50", align: "right", render: (r) => html`<span class="num">${f.ms(r[1])}</span>` },
      { label: "First token p95", align: "right", render: (r) => html`<span class="num">${f.ms(r[2])}</span>` }, { label: "Latency p50", align: "right", render: (r) => html`<span class="num">${f.ms(r[3])}</span>` },
      { label: "Output speed", align: "right", render: (r) => html`<span class="num">${r[4]} tok/s</span>` }],
      rows: [["claude-sonnet-5-5", 690, 2200, 1920, 78], ["gpt-6.1-sol", 820, 2900, 2310, 92], ["gemini-4-hydrogen", 410, 1300, 1410, 140], ["claude-haiku-5-5", 280, 760, 610, 165], ["glm-5.3", 540, 1800, 1650, 70]] }) })}
  </div>`;
}

/* ---------------- reliability ---------------- */
export function reliability({ empty: isEmpty }) {
  const { x, n } = axis(); const k = factor();
  const h = head("Reliability", `Errors, failovers and sticky routing for ${who()} requests.`);
  if (isEmpty) return html`${h}${empty()}`;
  return html`${h}<div class="stack">
    <div class="grid grid-4">
      ${statPanel({ label: "Success rate", value: "98.7", unit: "%", deltaTone: "ok", delta: "Target 99%" })}
      ${statPanel({ label: "Errors", value: f.int(41 * k), sub: `${f.int(37 * k)} failed over before reaching the tool` })}
      ${statPanel({ label: "Sticky hit rate", value: "93.4", unit: "%", sub: "Prompt cache stays warm" })}
      ${statPanel({ label: "Cooldowns", value: "2", sub: "Accounts paused after a 429" })}
    </div>
    <div class="grid grid-2">
      ${panel({ title: "Errors by class", sub: "Failed over before reaching you: 37 of 41", body: chart({ kind: "stacked", x, fmt: (v) => v.toFixed(0), series: [
        { label: "quota (429)", data: series(n, 0, 0.4 * k, 0.8 * k) }, { label: "overloaded", data: series(n, 0, 0.2 * k, 0.4 * k) }, { label: "request (4xx)", data: series(n, 0, 0.1 * k, 0.2 * k) }] }) })}
      ${panel({ title: "Sticky routing", sub: "Share of requests that kept their account", body: chart({ kind: "area", x, fmt: (v) => `${v.toFixed(0)}%`, series: [{ label: "hit rate", data: series(n, 0, 93, 4) }] }) })}
    </div>
  </div>`;
}

/* ---------------- accounts (quota) ---------------- */
export function accountsView({ empty: isEmpty }) {
  const rows = scopeAccounts();
  const h = head("Accounts", `Quota use on ${who()} accounts: who used each window and how much is left.`);
  if (isEmpty || !rows.length) return html`${h}${empty()}`;
  return html`${h}${panel({ flush: true, body: table({ caption: "Quota by account", columns: [
    { label: "Account", render: (a) => html`<div class="row">${providerLogo(providers[a.provider])}<div class="cell-main"><span>${a.label}</span><small>${users.find((u) => u.id === a.owner).name}${scopeOf() === "all" ? ` · ${groupOf(a.owner)}` : ""}</small></div></div>` },
    { label: "Usage", render: (a) => html`<div class="stack" style="gap:var(--space-3);min-width:320px">${a.windows ? a.windows.map((w) => splitBar(a, w, { compact: true }))
      : html`<span class="muted" style="font-size:var(--text-sm)">${a.budget.unit === "usd" ? `${f.usd(a.budget.used)} of ${f.usd(a.budget.cap)}` : `${f.tokens(a.budget.used)} of ${f.tokens(a.budget.cap)}`} this ${a.budget.period === "balance" ? "balance" : a.budget.period}</span>`}</div>` },
    { label: "Value this month", align: "right", render: (a) => a.valueMonth ? html`<span class="num">${f.usd(a.valueMonth)}</span><div class="faint" style="font-size:var(--text-xs)">for ${f.usd(a.monthlyFee)} fee</div>` : html`<span class="faint">metered</span>` },
    { label: "Status", render: (a) => status(a.status) }], rows }) })}`;
}

/* ---------------- people ---------------- */
export function people({ empty: isEmpty }) {
  const h = head("People", `Usage per person in ${scopeOf() === "all" ? who().replace("'s", "") : me.group}.`);
  if (scopeOf() === "me") return html`${h}${panel({ body: emptyState({ icon: "users", title: "Switch to your group", body: "People compares everyone in a group. Choose My group above.", action: button({ label: "Show my group", action: "metrics-scope", attrs: 'data-value="group"' }) }) })}`;
  const rows = scopeUsers();
  if (isEmpty || !rows.length) return html`${h}${empty()}`;
  return html`${h}${panel({ flush: true, body: table({ caption: "Usage by person", columns: [
    { label: "Person", render: (u) => html`<div class="row">${avatar(u.name, true)}<div class="cell-main"><span>${u.name}${u.id === me.id ? " (you)" : ""}</span><small>${u.group}</small></div></div>` },
    { label: "Requests", align: "right", render: (u) => html`<span class="num">${f.int(u.spend7d * 9.1)}</span>` },
    { label: "Tokens", align: "right", render: (u) => html`<span class="num">${f.tokens(u.spend7d * 1.9e5)}</span>` },
    { label: "Cost", align: "right", render: (u) => html`<span class="num">${f.usd(u.spend7d)}</span>` },
    { label: "Own accounts", align: "right", render: (u) => html`<span class="num">${accounts.filter((a) => a.owner === u.id).length}</span>` },
    { label: "Used from others", align: "right", render: (u) => html`<span class="num">${f.pct(Math.min(60, u.spend7d / 6), 0)}</span>` }],
    rows: [...rows].sort((a, b) => b.spend7d - a.spend7d) }) })}`;
}

export const actions = {
  "metrics-scope": (el) => { state.ui.metricsScope = el.dataset.value; render(); },
  "app-nudge-off": () => { state.ui.appNudge = "off"; render(); },
};
