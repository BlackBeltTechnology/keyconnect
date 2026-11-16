// User views: sign-in, overview, usage dashboard, models, keys, connect tools, notifications, settings.
import { html } from "../lib/html.js";
import { chart, gauge, scatter, barList } from "../lib/charts.js";
import * as f from "../lib/format.js";
import { icon, button, badge, panel, stat, statPanel, quotaBar, usageTone, table, tabs, segmented, field, input, select, toggle, alert, emptyState,
  kv, copyable, pageHead, modal, drawer, timeRange, status, providerLogo } from "../components/ui.js";
import { me, accounts, models as MODELS, keys as KEYS, events, providers, series, timeAxis, userById } from "../data/mock.js";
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
  const grant = a.share.grants.find((g) => (g.type === "user" && g.subject === me.id) || (g.type === "group" && me.groups.includes(g.subject)));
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

/* ---------------- overview ---------------- */
export function overview({ empty }) {
  const { x, n } = axis();
  const usable = accounts.filter((a) => a.status !== "disabled").map((a) => ({ a, c: myCapacity(a) })).filter((r) => r.c.pct > 0 || r.a.owner === me.id);
  if (empty) return html`${pageHead({ title: `Good afternoon, ${me.name.split(" ")[0]}` })}
    ${panel({ body: emptyState({ icon: "plug", title: "Connect your first AI account", body: "Add a Claude, ChatGPT, Copilot or API key account, or wait until a teammate shares one with you. Usage and quota show up here as soon as you send a request.",
      action: html`<div class="row">${button({ label: "Connect account", icon: "plus", variant: "primary", href: "#/accounts/new" })}${button({ label: "Set up tools", href: "#/tools" })}</div>` }) })}`;
  return html`
  ${pageHead({ title: `Good afternoon, ${me.name.split(" ")[0]}`, desc: "Your AI usage, the capacity you can use right now, and what needs attention.",
    actions: html`${timeRange(state.range)}${button({ label: "Open metrics", icon: "chart-line", href: "#/usage" })}` })}
  <div class="stack">
    ${alert({ tone: "warn", title: "One shared account needs attention", body: "Claude Pro (Kenji Watanabe) needs a re-login. Requests use other Claude accounts until then; nothing for you to do.", actions: button({ label: "View account", size: "sm", href: "#/accounts/a5" }) })}
    <div class="grid grid-4">
      ${statPanel({ label: "Spend this week", value: "$214.60", delta: "+12% vs last week", sub: "List-price value, incl. subscriptions", help: "Cost at provider list price. Subscription use costs you nothing extra but is counted at list price to compare value." })}
      ${statPanel({ label: "Requests (24h)", value: "1,906", delta: "98.7% succeeded", deltaTone: "ok" })}
      ${statPanel({ label: "Tokens (24h)", value: "41.8", unit: "M", sub: "62% served from prompt cache" })}
      ${statPanel({ label: "Median time to first token", value: "640", unit: "ms", sub: "p95 2.1 s" })}
    </div>
    <div class="grid grid-3">
      ${panel({ title: "Requests and cost", sub: `Last ${state.range}`, span: "span-2", body: chart({ kind: "area", x, height: 240, fmt: (v) => v.toFixed(0),
        series: [{ label: "Requests", data: series(n, 0, 18, 10, 0, 42) }, { label: "Cost (USD x10)", data: series(n, 0, 6, 5, 0, 16) }] }) })}
      ${panel({ title: "Top models", sub: "By requests", body: barList([{ label: "claude-sonnet-5-5", value: 812 }, { label: "gpt-6.1-sol", value: 433 }, { label: "gemini-4-hydrogen", value: 291 }, { label: "claude-haiku-5-5", value: 240 }, { label: "glm-5.3", value: 130 }], { fmt: f.int }) })}
    </div>
    <div class="grid grid-2">
      ${panel({ title: "Capacity you can use now", sub: "Your share on each account, live from provider headers and usage endpoints", flush: true,
        actions: button({ label: "All accounts", size: "sm", variant: "ghost", href: "#/accounts" }),
        body: html`<ul class="list">${usable.slice(0, 6).map(({ a, c }) => html`<li>${providerLogo(providers[a.provider])}<div class="grow stack" style="gap:var(--space-1)">
          <div class="row-between"><a href="#/accounts/${a.id}" style="color:var(--text);text-decoration:none;font-weight:var(--weight-medium)">${a.label}</a>${a.status !== "active" ? status(a.status) : html`<span class="faint" style="font-size:var(--text-xs)">${a.owner === me.id ? "Yours" : `Shared by ${userById(a.owner).name}`}</span>`}</div>
          ${quotaBar({ segments: [{ pct: c.pct, kind: c.pct < 15 ? "danger" : c.pct < 35 ? "warn" : "me" }], meta: html`<span>${c.label}</span>${c.reset ? html`<span>resets in ${f.duration(c.reset)}</span>` : ""}`, aria: `${a.label} capacity left` })}
        </div></li>`)}</ul>` })}
      ${panel({ title: "Recent activity", flush: true, actions: button({ label: "All notifications", size: "sm", variant: "ghost", href: "#/notifications" }),
        body: html`<ul class="list">${events.slice(0, 5).map((e) => html`<li><span class="icon-badge ${e.tone}">${icon(e.icon, "icon-sm")}</span><div class="grow"><div style="font-size:var(--text-sm);font-weight:var(--weight-medium)">${e.title}</div>
          <div class="muted" style="font-size:var(--text-sm)">${e.body}</div></div><span class="faint" style="font-size:var(--text-xs);white-space:nowrap">${f.ago(e.min)}</span></li>`)}</ul>` })}
    </div>
  </div>`;
}

/* ---------------- usage (metrics dashboard) ---------------- */
export function usage({ empty }) {
  const { x, n } = axis();
  const head = pageHead({ title: "Usage", desc: "Your requests across every provider and account you can use. Open the full metrics view for custom queries and longer history.",
    actions: html`${timeRange(state.range)}${button({ icon: "refresh", variant: "ghost", title: "Refresh" })}${button({ label: "Open metrics", icon: "external-link" })}` });
  const vars = html`<div class="row wrap" style="margin-bottom:var(--space-4);gap:var(--space-3)" role="group" aria-label="Dashboard filters">
    ${[["v-provider", "Provider", ["All providers", "Anthropic", "ChatGPT (Codex)", "GitHub Copilot", "Gemini CLI", "OpenAI API"]], ["v-model", "Model", ["All models", "claude-sonnet-5-5", "gpt-6.1-sol", "gemini-4-hydrogen"]],
      ["v-account", "Account", ["All accounts", "Claude Max 20x", "ChatGPT Pro", "Copilot Business"]], ["v-key", "API key", ["All keys", "pi on laptop", "Claude Code workstation", "CI evaluation runner"]]]
      .map(([id, label, opts]) => html`<div class="row" style="gap:var(--space-2)"><label class="label muted" for="${id}">${label}</label><div style="width:190px">${select({ id, options: opts })}</div></div>`)}</div>`;
  if (empty) return html`${head}${vars}${panel({ body: emptyState({ icon: "chart-line", title: "No requests in this time range", body: "Send a request through KeyConnect from pi, Claude Code or any OpenAI SDK, or pick a longer time range.", action: button({ label: "Show last 30 days", action: "range", attrs: 'data-value="30d"' }) }) })}`;
  return html`${head}${vars}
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

/* ---------------- models ---------------- */
const blended = (m) => (m.cost ? (m.cost.input * 3 + m.cost.output) / 4 : null);
export function models({ empty }) {
  const q = (state.ui.modelQuery || "").toLowerCase();
  const only = state.ui.modelOnly !== "all";
  const cap = state.ui.modelCap || "any";
  const list = MODELS.filter((m) => (cap === "any" || (cap === "reasoning" ? m.reasoning : (m.input || []).includes("image"))) && (!q || m.id.includes(q) || (m.name || "").toLowerCase().includes(q)) && (!only || accounts.some((a) => a.provider === m.via && myCapacity(a).pct > 0)));
  const head = pageHead({ title: "Models", desc: "Every model you can reach through KeyConnect, with independent benchmarks, your own measured speed, and the quota you have left. The list updates every hour.",
    actions: html`<span class="faint" style="font-size:var(--text-sm)">Catalog updated 12 minutes ago</span>` });
  const filters = html`<div class="row wrap" style="gap:var(--space-3);margin-bottom:var(--space-4)">
    <div class="input-affix" style="width:280px">${icon("search")}<label class="sr-only" for="model-q">Search models</label><input class="input" id="model-q" placeholder="Search models" value="${state.ui.modelQuery || ""}" data-input="model-q"></div>
    ${segmented([{ id: "mine", label: "Available to me" }, { id: "all", label: "All models" }], only ? "mine" : "all", "model-only", "Model scope")}
    ${segmented([{ id: "any", label: "Any" }, { id: "reasoning", label: "Reasoning" }, { id: "vision", label: "Image input" }], state.ui.modelCap || "any", "model-cap", "Capability")}</div>`;
  if (empty || !list.length) return html`${head}${filters}${panel({ body: emptyState({ icon: "cpu", title: q ? `No models match "${q}"` : "No models available to you yet",
    body: q ? "Check the spelling or search all models instead of only the ones available to you." : "Connect an account or ask a teammate to share one. Models appear here within the hour.", action: q ? button({ label: "Clear search", action: "model-clear" }) : button({ label: "Connect account", variant: "primary", href: "#/accounts/new" }) }) })}`;
  const pts = list.filter((m) => m.aa && blended(m)).map((m) => ({ x: blended(m), y: m.aa, label: m.id, highlight: m.myRequests7d > 1000 }));
  return html`${head}${filters}
  <div class="stack">
    <div class="grid grid-3">
      ${panel({ title: "Intelligence vs price", sub: "Highlighted: models you used most this week", span: "span-2",
        body: html`${scatter(pts, { xLabel: "Blended price per 1M tokens (3:1 input:output, log scale)", yLabel: "Intelligence index", xFmt: (v) => `$${v < 1 ? v.toFixed(2) : v.toFixed(0)}`, yFmt: (v) => v.toFixed(0), logX: true, height: 280 })}
          <p class="attribution" style="margin-top:var(--space-2)">Benchmarks: <a href="https://artificialanalysis.ai/" target="_blank" rel="noopener">Artificial Analysis</a> (mock values in this mockup). Limits and prices: models.dev.</p>` })}
      ${panel({ title: "Suggested for you", sub: "From your last 7 days", body: html`<ul class="list" style="margin:0 calc(-1 * var(--space-4))">
        <li>${icon("arrows-exchange", "info")}<div class="grow" style="font-size:var(--text-sm)"><strong>gemini-4-hydrogen</strong> scores close to claude-sonnet-5-5 on intelligence at 25% lower price, and you have 64% of a shared window left.</div></li>
        <li>${icon("bolt", "ok")}<div class="grow" style="font-size:var(--text-sm)"><strong>claude-haiku-5-5</strong> is 2.2x faster for your short agent turns; your median prompt is 3.1k tokens.</div></li>
        <li>${icon("sparkles", "warn")}<div class="grow" style="font-size:var(--text-sm)"><strong>claude-fable-5-2</strong> is new since Monday and available on Claude Max 20x.</div></li></ul>` })}
    </div>
    ${panel({ title: `${list.length} models`, flush: true, body: table({ caption: "Model catalog", columns: [
      { label: "Model", render: (m) => html`<div class="cell-main"><span class="row"><span class="mono">${m.id}</span>${m.isNew ? badge("New", "accent") : ""}${m.source !== "models.dev" ? html`<span title="Metadata from ${m.source}">${badge(m.source, "outline")}</span>` : ""}</span><small>${m.name} · ${providers[m.via]?.name || m.provider}</small></div>` },
      { label: "Context", align: "right", render: (m) => html`<span class="num">${f.ctx(m.context)}</span>` },
      { label: "Price in / out", align: "right", render: (m) => m.cost ? html`<span class="num">$${m.cost.input} / $${m.cost.output}</span>` : html`<span class="faint">unknown</span>` },
      { label: "Intelligence", align: "right", render: (m) => m.aa ? html`<span class="num">${m.aa}</span>` : html`<span class="faint">-</span>` },
      { label: "Speed", align: "right", render: (m) => m.speed ? html`<span class="num">${m.speed} t/s</span>` : html`<span class="faint">-</span>` },
      { label: "Your p50", align: "right", render: (m) => m.myRequests7d ? html`<span class="num">${f.ms(m.myLatencyP50)}</span>` : html`<span class="faint">no use</span>` },
      { label: "Capability", render: (m) => html`<span class="row">${m.reasoning ? badge("reasoning") : ""}${(m.input || []).includes("image") ? badge("image") : ""}</span>` },
      { label: "Your quota now", render: (m) => { const a = accounts.find((x) => x.provider === m.via); const c = a ? myCapacity(a) : null;
        return c && c.pct > 0 ? html`<div style="min-width:130px">${quotaBar({ segments: [{ pct: c.pct, kind: c.pct < 15 ? "danger" : c.pct < 35 ? "warn" : "me" }], aria: `${m.id} quota left` })}<small class="faint">${f.pct(c.pct)} left</small></div>` : html`<span class="faint">not available</span>`; } },
      { label: "", render: (m) => button({ label: "Details", size: "sm", variant: "ghost", action: "model-detail", attrs: `data-id="${m.id}"` }) }],
      rows: list }) })}
  </div>`;
}

function modelDrawer(id) {
  const m = MODELS.find((x) => x.id === id);
  const accs = accounts.filter((a) => a.provider === m.via);
  return drawer({ title: m.name, sub: html`<span class="mono">${m.id}</span>`, body: html`
    <div class="grid grid-2">${statPanel({ label: "Intelligence index", value: m.aa ?? "-", sub: "Artificial Analysis" })}${statPanel({ label: "Output speed", value: m.speed ?? "-", unit: "t/s" })}</div>
    ${kv([["Context window", f.ctx(m.context)], ["Max output", f.ctx(m.output)], ["Price per 1M", m.cost ? `$${m.cost.input} in, $${m.cost.output} out${m.cost.cache_read ? `, $${m.cost.cache_read} cache read` : ""}` : "unknown"],
      ["Reasoning efforts", m.efforts?.length ? m.efforts.join(", ") : m.reasoning ? "provider default" : "none"], ["Input", (m.input || []).join(", ")], ["Released", m.release],
      ["Metadata source", `${m.source}, registered into LiteLLM 12 minutes ago`], ["Dialect for pi", m.provider === "anthropic" ? "anthropic-messages" : m.provider === "openai" ? "openai-responses" : "openai-completions"]])}
    <h3>Reachable through</h3>
    ${accs.length ? html`<div class="stack">${accs.map((a) => { const c = myCapacity(a); return quotaBar({ label: a.label, right: c.label, segments: [{ pct: c.pct, kind: "me" }] }); })}</div>` : html`<p class="muted">No account you can use offers this model.</p>`}
    <p class="attribution">Benchmarks from <a href="https://artificialanalysis.ai/" target="_blank" rel="noopener">Artificial Analysis</a>, mock values here.</p>`,
    foot: html`${button({ label: "Close", action: "close-overlay" })}${button({ label: "Copy model id", icon: "copy", variant: "primary", action: "copy", attrs: `data-copy="${m.id}"` })}` });
}

/* ---------------- keys ---------------- */
export function keys({ empty }) {
  const rows = empty ? [] : KEYS;
  return html`${pageHead({ title: "API keys", desc: "Keys let your tools call KeyConnect. Each key can be limited to some models and given its own spending cap. A key is shown once, when you create it.",
    actions: button({ label: "Create key", icon: "plus", variant: "primary", action: "key-new" }) })}
  ${panel({ flush: true, body: table({ caption: "API keys", columns: [
    { label: "Name", render: (k) => html`<div class="cell-main"><span>${k.name}</span><small class="mono">${k.prefix}…</small></div>` },
    { label: "Allowed models", render: (k) => html`<span class="mono" style="font-size:var(--text-xs)">${k.scope}</span>` },
    { label: "Cap", render: (k) => k.cap || html`<span class="faint">Your limits</span>` },
    { label: "Spend (7d)", align: "right", render: (k) => html`<span class="num">${f.usd(k.spend7d)}</span>` },
    { label: "Last used", render: (k) => f.ago(k.lastUsedMin) }, { label: "Created", key: "created" },
    { label: "Status", render: (k) => status(k.status) },
    { label: "", align: "right", render: (k) => k.status === "active" ? html`<span class="row" style="justify-content:flex-end">${button({ label: "Rotate", size: "sm", icon: "rotate", action: "key-rotate", attrs: `data-id="${k.id}"` })}${button({ icon: "trash", size: "sm", variant: "ghost", title: `Revoke ${k.name}`, action: "key-revoke", attrs: `data-id="${k.id}"` })}</span>` : "" }],
    rows, empty: emptyState({ icon: "key", title: "No API keys yet", body: "Create a key for each tool or machine, so you can revoke one without breaking the others.", action: button({ label: "Create key", icon: "plus", variant: "primary", action: "key-new" }) }) }) })}`;
}

const keyForm = () => modal({ title: "Create API key", body: html`
  ${field({ id: "k-name", label: "Name", hint: "Where you will use it, for example \"pi on laptop\".", control: input({ id: "k-name", placeholder: "pi on laptop" }) })}
  <fieldset class="stack"><legend class="label">Allowed models</legend>
    <label class="radio-card"><input type="radio" name="k-scope" checked><div><strong>All models I can use</strong><div class="muted" style="font-size:var(--text-sm)">Includes models added later.</div></div></label>
    <label class="radio-card"><input type="radio" name="k-scope"><div><strong>Only these models</strong><div class="muted" style="font-size:var(--text-sm)">Patterns allowed, for example anthropic/*.</div></div></label></fieldset>
  <div class="grid grid-2">${field({ id: "k-cap", label: "Spending cap", optional: true, hint: "Per week, at list price.", control: input({ id: "k-cap", placeholder: "$25", mono: true }) })}
    ${field({ id: "k-exp", label: "Expires", control: select({ id: "k-exp", options: ["Never", "In 30 days", "In 90 days", "In 1 year"] }) })}</div>`,
  foot: html`${button({ label: "Cancel", action: "close-overlay" })}${button({ label: "Create key", variant: "primary", action: "key-created" })}` });

const keyShown = () => modal({ title: "Copy your new key", body: html`
  ${alert({ tone: "warn", title: "This is the only time the key is shown", body: "KeyConnect stores only a hash. If you lose it, rotate the key to get a new one." })}
  ${copyable("kc_live_Rt83nUq0ZxVb2LmP7sYw4K1eHdJ9")}
  <p class="muted" style="font-size:var(--text-sm)">The desktop app can write it into your tools for you on the Connect tools page.</p>`,
  foot: html`${button({ label: "Set up tools", href: "#/tools" })}${button({ label: "Done", variant: "primary", action: "close-overlay" })}` });

/* ---------------- connect tools ---------------- */
const TOOLS = [
  { id: "pi", name: "pi", status: "connected", desc: "One \"keyconnect\" provider with every model you can use, refreshed automatically when the catalog changes.",
    auto: "Installs the KeyConnect pi extension and sets your key.", manual: "pi install npm:@northwind/keyconnect-pi\nexport KEYCONNECT_URL=https://keys.northwind-labs.dev\nexport KEYCONNECT_KEY=kc_live_7Hq2…", note: "Claude goes through anthropic-messages and GPT through openai-responses, so thinking signatures survive." },
  { id: "claude", name: "Claude Code", status: "connected", desc: "Uses its native Anthropic API through KeyConnect. Model ids stay unchanged.",
    auto: "Writes ANTHROPIC_BASE_URL and your key to ~/.claude/settings.json.", manual: "export ANTHROPIC_BASE_URL=https://keys.northwind-labs.dev\nexport ANTHROPIC_AUTH_TOKEN=kc_live_c91F…" },
  { id: "codex", name: "Codex CLI", status: "not_set", desc: "Uses the OpenAI Responses API through KeyConnect.",
    auto: "Adds a keyconnect provider to ~/.codex/config.toml.", manual: "[model_providers.keyconnect]\nname = \"KeyConnect\"\nbase_url = \"https://keys.northwind-labs.dev/v1\"\nwire_api = \"responses\"\nenv_key = \"KEYCONNECT_KEY\"" },
  { id: "opencode", name: "OpenCode", status: "not_set", desc: "Adds KeyConnect as a provider in opencode.json.", auto: "Writes the provider block to ~/.config/opencode/opencode.json.",
    manual: "{ \"provider\": { \"keyconnect\": { \"npm\": \"@ai-sdk/openai-compatible\",\n  \"options\": { \"baseURL\": \"https://keys.northwind-labs.dev/v1\" } } } }" },
  { id: "sdk", name: "OpenAI or Anthropic SDK", status: "manual", desc: "Any SDK works by changing the base URL.", manual: "from openai import OpenAI\nclient = OpenAI(base_url=\"https://keys.northwind-labs.dev/v1\", api_key=os.environ[\"KEYCONNECT_KEY\"])" },
];
export function tools() {
  return html`${pageHead({ title: "Connect tools", desc: "Point your coding tools at KeyConnect. The desktop app writes the settings for you and updates them when a key rotates or new models arrive." })}
  <div class="stack">
    ${alert({ tone: "ok", title: "Desktop app is running", body: "Watching for key rotations and catalog updates. Last sync 2 minutes ago." })}
    <div class="grid grid-2">${TOOLS.map((t) => panel({ title: t.name, icon: "terminal-2",
      actions: t.status === "connected" ? badge("Configured", "ok", "circle-check") : t.status === "manual" ? badge("Manual setup", "outline") : badge("Not set up", "outline"),
      body: html`<div class="stack"><p class="muted" style="font-size:var(--text-sm)">${t.desc}</p>${t.note ? html`<p style="font-size:var(--text-sm)">${icon("info-circle", "icon-sm info")} ${t.note}</p>` : ""}
        ${t.auto ? html`<div class="row-between" style="padding:var(--space-3);border:1px solid var(--border);border-radius:var(--radius-md)"><span style="font-size:var(--text-sm)">${t.auto}</span>
          ${button({ label: t.status === "connected" ? "Re-apply" : "Set up automatically", size: "sm", variant: t.status === "connected" ? "" : "primary", action: "tool-apply", attrs: `data-name="${t.name}"` })}</div>` : ""}
        <details><summary class="muted" style="cursor:pointer;font-size:var(--text-sm)">Manual setup</summary><div class="code" style="margin-top:var(--space-2)">${t.manual}</div></details></div>` }))}</div>
  </div>`;
}

/* ---------------- notifications ---------------- */
export function notifications({ empty }) {
  const kind = state.ui.notifKind || "all";
  const list = empty ? [] : events.filter((e) => kind === "all" || e.kind === kind);
  return html`${pageHead({ title: "Notifications", desc: "Events about your accounts, keys and the accounts you use. Important ones also appear as desktop notifications." , actions: button({ label: "Mark all read", icon: "check" }) })}
  ${tabs([{ id: "all", label: "All", count: events.length }, { id: "reauth", label: "Re-login" }, { id: "quota", label: "Quota" }, { id: "cooldown", label: "Cooldowns" }, { id: "catalog", label: "New models" }, { id: "key", label: "Keys" }], kind, "notif-kind")}
  <div class="grid grid-3">
    ${panel({ flush: true, span: "span-2", body: list.length ? html`<ul class="list">${list.map((e) => html`<li><span class="icon-badge ${e.tone}">${icon(e.icon, "icon-sm")}</span>
      <div class="grow"><div class="row-between"><strong style="font-size:var(--text-sm)">${e.title}</strong><span class="faint" style="font-size:var(--text-xs);white-space:nowrap">${f.ago(e.min)}</span></div>
      <div class="muted" style="font-size:var(--text-sm)">${e.body}</div></div></li>`)}</ul>` : emptyState({ icon: "bell", title: "You are all caught up", body: "New events about your accounts and keys show up here." }) })}
    ${panel({ title: "Desktop notifications", body: html`<div class="stack">
      ${toggle({ id: "n-reauth", label: "An account of mine needs re-login", checked: true })}${toggle({ id: "n-expiring", label: "A token of mine is about to expire", checked: true })}
      ${toggle({ id: "n-quota", label: "Quota passes 80% and 95%", checked: true })}${toggle({ id: "n-key", label: "A key was rotated or revoked", checked: true })}
      ${toggle({ id: "n-catalog", label: "New models I can use", checked: false })}${toggle({ id: "n-guest", label: "Someone starts using my shared account", checked: false })}
      <p class="faint" style="font-size:var(--text-xs)">Re-login alerts cannot be turned off for accounts you own, because shared capacity stops until you sign in again.</p></div>` })}
  </div>`;
}

/* ---------------- settings ---------------- */
export function settings() {
  return html`${pageHead({ title: "Settings", desc: "Your profile comes from Keycloak. Appearance and desktop app settings are stored on this computer." })}
  <div class="grid grid-2">
    ${panel({ title: "Profile", sub: "Managed in Keycloak", body: kv([["Name", me.name], ["Email", me.email], ["Groups", me.groups.join(", ")], ["Role", state.role === "admin" ? "Administrator" : "Member"]]),
      foot: html`<a href="#" class="row" style="display:inline-flex">${icon("external-link", "icon-sm")} Manage account in Keycloak</a>` })}
    ${panel({ title: "Appearance", body: html`<fieldset class="stack"><legend class="sr-only">Theme</legend>
      ${[["dark", "Dark", "Default"], ["light", "Light", ""], ["contrast", "High contrast", "Stronger borders and text"]].map(([id, label, hint]) => html`<label class="radio-card"><input type="radio" name="theme" value="${id}" data-action="set-theme" ${state.theme === id ? "checked" : ""}><div><strong>${label}</strong>${hint ? html`<div class="muted" style="font-size:var(--text-sm)">${hint}</div>` : ""}</div></label>`)}</fieldset>` })}
    ${panel({ title: "Desktop app", body: html`<div class="stack">${toggle({ id: "d-login", label: "Start when I log in to this computer", checked: true })}${toggle({ id: "d-tray", label: "Show in menu bar", checked: true })}
      ${toggle({ id: "d-auto", label: "Update tool settings automatically", checked: true })}${kv([["Version", "0.9.0"], ["Connected to", "keys.northwind-labs.dev"], ["Last event", "2 minutes ago"]])}</div>` })}
    ${panel({ title: "Session", body: html`<div class="stack"><p class="muted" style="font-size:var(--text-sm)">Signing out removes your session from this computer. Your API keys keep working.</p><div>${button({ label: "Sign out", icon: "logout", variant: "danger", href: "#/login" })}</div></div>` })}
  </div>`;
}

export const actions = {
  "model-detail": (el) => openOverlay(() => modelDrawer(el.dataset.id)),
  "model-only": (el) => { state.ui.modelOnly = el.dataset.value; render(); },
  "model-cap": (el) => { state.ui.modelCap = el.dataset.value; render(); },
  "model-q": (el) => { state.ui.modelQuery = el.value; clearTimeout(actions._t); actions._t = setTimeout(() => { render(); const i = document.getElementById("model-q"); i?.focus(); i?.setSelectionRange(i.value.length, i.value.length); }, 250); },
  "model-clear": () => { state.ui.modelQuery = ""; render(); },
  "key-new": () => openOverlay(keyForm),
  "key-created": () => openOverlay(keyShown),
  "key-rotate": (el) => openOverlay(keyShown),
  "key-revoke": (el) => { const k = KEYS.find((x) => x.id === el.dataset.id); openOverlay(() => modal({ title: `Revoke "${k.name}"?`, body: html`<p>Tools using this key stop working immediately. This cannot be undone; create a new key if you need access again.</p>`,
    foot: html`${button({ label: "Keep key", action: "close-overlay" })}${button({ label: "Revoke key", variant: "danger", action: "key-revoked", attrs: `data-id="${k.id}"` })}` })); },
  "key-revoked": (el) => { KEYS.find((x) => x.id === el.dataset.id).status = "revoked"; closeOverlay(); toast("Key revoked", "Tools using it will get 401 errors from now on.", "trash"); },
  "tool-apply": (el) => toast(`${el.dataset.name} configured`, "Restart the tool if it is already running.", "circle-check"),
  "notif-kind": (el) => { state.ui.notifKind = el.dataset.value; render(); },
  "set-theme": (el) => { state.theme = el.value; localStorage.setItem("kc-theme", el.value); render(); },
};
