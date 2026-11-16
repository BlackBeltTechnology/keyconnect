// User views: sign-in, overview, usage dashboard, models, keys, connect tools, notifications, settings.
import { html } from "../lib/html.js";
import { chart, gauge, scatter, barList } from "../lib/charts.js";
import * as f from "../lib/format.js";
import { icon, button, badge, panel, stat, statPanel, quotaBar, usageTone, table, tabs, segmented, field, input, select, toggle, alert, emptyState,
  kv, copyable, pageHead, modal, drawer, timeRange, status, providerLogo } from "../components/ui.js";
import { me, groupAccounts as accounts, models as MODELS, keys as KEYS, events, providers, series, timeAxis, userById } from "../data/mock.js";
import { state, render, openOverlay, closeOverlay, toast } from "../app.js";

const RANGES = { "1h": [60, 60], "24h": [96, 900], "7d": [168, 3600], "30d": [120, 21600] };
const axis = () => { const [n, step] = RANGES[state.range]; return { n, step, x: timeAxis(n, step) }; };

/** Capacity the signed-in user can draw from on each account (their effective share). */
export const reserveOf = (a) => 100 - a.share.public - a.share.grants.reduce((t, g) => t + (g.pct || 0), 0);
export function myCapacity(a) {
  if (a.status === "needs_reauth") return { pct: 0, label: "Paused until the owner signs in again" };
  if (a.owner === me.id) {
    if (a.windows) { const w = a.windows[0]; return { pct: 100 - w.used, label: `${f.pct(100 - w.used)} of window left`, reset: w.resetMin }; }
    return { pct: (1 - a.budget.used / a.budget.cap) * 100, label: a.budget.unit === "usd" ? `${f.usd(a.budget.cap - a.budget.used)} left this ${a.budget.period}` : `${f.tokens(a.budget.cap - a.budget.used)} tokens left` };
  }
  const grant = a.share.grants.find((g) => g.subject === me.id);
  if (a.windows) {
    const w = a.windows[0];
    const share = (grant?.pct || 0) + a.share.public;
    const usedByGuests = w.split.grant + w.split.public;
    const left = Math.max(0, Math.min(share - usedByGuests, 100 - w.used));
    return { pct: share ? (left / share) * 100 : 0, label: share ? `${f.pct(share ? (left / share) * 100 : 0)} of your ${share}% share left` : "Not shared with you", reset: w.resetMin, share };
  }
  const cap = (grant?.usd || 0) + (a.share.mode === "usd" ? a.share.public : 0);
  if (a.share.mode === "tokens") return { pct: 58, label: `${f.tokens(a.share.public * 0.58)} tokens left this week`, share: a.share.public };
  return { pct: cap ? 64 : 0, label: cap ? `${f.usd(cap * 0.64)} of ${f.usd(cap)} left this ${a.share.period}` : "Not shared with you" };
}

/* ---------------- sign in ---------------- */
export const login = () => html`<div class="login-wrap"><div class="login-card stack-lg">
  <div class="row" style="gap:var(--space-3)"><span class="brand-mark" style="width:36px;height:36px">${icon("key")}</span>
    <div><h1 style="font-size:var(--text-xl)">KeyConnect</h1><p class="muted" style="font-size:var(--text-sm)">Shared AI accounts for Northwind Labs</p></div></div>
  ${panel({ body: html`<form class="stack" style="padding-top:var(--space-4)" onsubmit="location.hash='#/';return false">
    ${field({ id: "server", label: "Server address", hint: "The KeyConnect server your team runs.", control: input({ id: "server", value: "https://keys.northwind-labs.dev", type: "url" }) })}
    <button class="btn btn-primary" type="submit" style="height:40px">${icon("login")}<span>Sign in with Keycloak</span></button>
    <p class="muted" style="font-size:var(--text-sm)">Your browser opens the Northwind Labs sign-in page. You come back here automatically once you are signed in.</p>
  </form>` })}
  <p class="faint" style="font-size:var(--text-xs)">Desktop app 0.9.0 · server 0.9.0 (LiteLLM 1.111.0)</p></div></div>`;

/* ---------------- usage (metrics dashboard) ---------------- */
export function usage({ empty }) {
  const { x, n } = axis();
  const scope = state.ui.metricsScope || "me";
  const scopes = [{ id: "me", label: "Me" }, { id: "group", label: `My group (${me.group})` }, ...(state.role === "admin" ? [{ id: "all", label: "All groups" }] : [])];
  const who = { me: "Your requests", group: `Requests from everyone in ${me.group}`, all: "Requests from every group" }[scope] || "Your requests";
  const head = pageHead({ title: "Metrics", desc: `${who} across every provider and account. Open the full metrics view for custom queries and longer history.`,
    actions: html`${timeRange(state.range)}${button({ icon: "refresh", variant: "ghost", title: "Refresh" })}${button({ label: "Open full metrics", icon: "external-link" })}` });
  const scopeBar = html`<div class="row wrap" style="margin-bottom:var(--space-3);gap:var(--space-3)">${segmented(scopes, scope, "metrics-scope", "Whose usage")}
    ${scope === "all" ? html`<div style="width:190px">${select({ id: "v-group", label: "Group", options: ["All groups", "platform", "data-science", "design"] })}</div>` : ""}</div>`;
  const vars = html`<div class="row wrap" style="margin-bottom:var(--space-4);gap:var(--space-3)" role="group" aria-label="Dashboard filters">
    ${[["v-provider", "Provider", ["All providers", "Anthropic", "ChatGPT (Codex)", "GitHub Copilot", "Gemini CLI", "OpenAI API"]], ["v-model", "Model", ["All models", "claude-sonnet-5-5", "gpt-6.1-sol", "gemini-4-hydrogen"]],
      ["v-account", "Account", ["All accounts", "Claude Max 20x", "ChatGPT Pro", "Copilot Business"]], ["v-key", "API key", ["All keys", "pi on laptop", "Claude Code workstation", "CI evaluation runner"]]]
      .map(([id, label, opts]) => html`<div class="row" style="gap:var(--space-2)"><label class="label muted" for="${id}">${label}</label><div style="width:190px">${select({ id, options: opts })}</div></div>`)}</div>`;
  if (empty) return html`${head}${scopeBar}${vars}${panel({ body: emptyState({ icon: "chart-line", title: "No requests in this time range", body: "Send a request through KeyConnect from pi, Claude Code or any OpenAI SDK, or pick a longer time range.", action: button({ label: "Show last 30 days", action: "range", attrs: 'data-value="30d"' }) }) })}`;
  return html`${head}${scopeBar}${vars}
  <div class="stack">
    <div class="grid grid-6">
      ${[["Cost", "$214.60", ""], ["Input tokens", "28.4", "M"], ["Output tokens", "3.9", "M"], ["Cache hit rate", "62.3", "%"], ["Latency p50", "1.84", "s"], ["Sticky hit rate", "93.4", "%"]]
        .map(([label, value, unit]) => statPanel({ label, value, unit }))}
    </div>
    <div class="grid grid-2">
      ${panel({ title: "Tokens by model", sub: "Stacked, input + output", body: chart({ kind: "stacked", x, fmt: f.tokens, series: [
        { label: "claude-sonnet-5-5", data: series(n, 0, 120e3, 60e3, 0, 300e3) }, { label: "gpt-6.1-sol", data: series(n, 0, 60e3, 40e3, 0, 160e3) },
        { label: "gemini-4-hydrogen", data: series(n, 0, 40e3, 20e3, 0, 90e3) }, { label: "claude-haiku-5-5", data: series(n, 0, 30e3, 20e3, 0, 40e3) }] }) })}
      ${panel({ title: "Cost by provider", sub: "USD at list price", body: chart({ kind: "bars", x: x.filter((_, i) => i % 4 === 0), fmt: (v) => `$${v.toFixed(1)}`, series: [
        { label: "Anthropic", data: series(Math.ceil(n / 4), 0, 3, 2, 0, 6) }, { label: "ChatGPT (Codex)", data: series(Math.ceil(n / 4), 0, 1.5, 1, 0, 3) }] }) })}
      ${panel({ title: "Latency", sub: "End to end, all models", body: chart({ kind: "line", x, fmt: f.ms, series: [{ label: "p50", data: series(n, 0, 1700, 400) }, { label: "p95", data: series(n, 0, 5200, 1200), dash: true }] }) })}
      ${panel({ title: "Time to first token", body: chart({ kind: "line", x, fmt: f.ms, series: [{ label: "p50", data: series(n, 0, 620, 160) }, { label: "p95", data: series(n, 0, 2100, 500), dash: true }] }) })}
      ${panel({ title: "Errors by class", sub: "Failed over before reaching you: 37 of 41", body: chart({ kind: "stacked", x, fmt: (v) => v.toFixed(0), series: [
        { label: "quota (429)", data: series(n, 0, 0.4, 0.8) }, { label: "overloaded", data: series(n, 0, 0.2, 0.4) }, { label: "request (4xx)", data: series(n, 0, 0.1, 0.2) }] }) })}
      ${panel({ title: "Sticky routing", sub: "Share of requests that kept their account (prompt cache stays warm)", body: chart({ kind: "area", x, fmt: (v) => `${v.toFixed(0)}%`, series: [{ label: "hit rate", data: series(n, 0, 93, 4) }] }) })}
    </div>
    ${panel({ title: "Breakdown by model", flush: true, body: table({ caption: "Usage by model", columns: [
      { label: "Model", render: (r) => html`<span class="mono">${r.m}</span>` }, { label: "Account", key: "a" }, { label: "Requests", align: "right", render: (r) => html`<span class="num">${f.int(r.req)}</span>` },
      { label: "Input", align: "right", render: (r) => html`<span class="num">${f.tokens(r.in)}</span>` }, { label: "Output", align: "right", render: (r) => html`<span class="num">${f.tokens(r.out)}</span>` },
      { label: "Cache read", align: "right", render: (r) => html`<span class="num">${f.tokens(r.cache)}</span>` }, { label: "Cost", align: "right", render: (r) => html`<span class="num">${f.usd(r.cost)}</span>` },
      { label: "p50", align: "right", render: (r) => html`<span class="num">${f.ms(r.p50)}</span>` }],
      rows: [{ m: "claude-sonnet-5-5", a: "Claude Max 20x", req: 812, in: 14.2e6, out: 1.9e6, cache: 9.8e6, cost: 104.6, p50: 1920 },
        { m: "gpt-6.1-sol", a: "ChatGPT Pro", req: 433, in: 7.1e6, out: 1.1e6, cache: 4.2e6, cost: 57.2, p50: 2310 },
        { m: "gemini-4-hydrogen", a: "Copilot Business", req: 291, in: 4.0e6, out: 0.5e6, cache: 1.9e6, cost: 22.4, p50: 1410 },
        { m: "claude-haiku-5-5", a: "Claude Max 20x", req: 240, in: 2.4e6, out: 0.3e6, cache: 1.6e6, cost: 2.1, p50: 610 },
        { m: "glm-5.3", a: "GLM Coding Plan", req: 130, in: 0.7e6, out: 0.1e6, cache: 0.2e6, cost: 1.4, p50: 1650 }] }) })}
  </div>`;
}

export const actions = {
  "metrics-scope": (el) => { state.ui.metricsScope = el.dataset.value; render(); },
};
