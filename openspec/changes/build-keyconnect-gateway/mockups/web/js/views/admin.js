// Admin console (Keycloak admin role): sees everything, configures everything.
import { html, raw } from "../lib/html.js";
import { chart, gauge, barList } from "../lib/charts.js";
import * as f from "../lib/format.js";
import { icon, button, badge, panel, statPanel, quotaBar, usageTone, table, tabs, segmented, field, input, select, toggle, alert, emptyState,
  kv, pageHead, modal, drawer, status, planBadge, providerLogo, avatar, gwLink, GATEWAY } from "../components/ui.js";
import { users as USERS, groups, accounts, providers, userById, catalog, updates, audit, routing, policy, series, timeAxis } from "../data/mock.js";
import { state, render, openOverlay, closeOverlay, toast } from "../app.js";

/* ---------------- overview ---------------- */
export function overview() {
  const x = timeAxis(96, 900);
  const attention = accounts.filter((a) => ["needs_reauth", "expiring", "cooldown"].includes(a.status));
  return html`${pageHead({ title: "Admin overview", desc: "Health of the gateway, the shared account pool and the data sources behind it.", actions: html`${button({ label: "Open admin metrics", icon: "external-link" })}` })}
  <div class="stack">
    ${alert({ tone: "warn", title: "Gateway update 1.112.2 is blocked", body: "1 of 1,284 checks failed (quota sharing scenario). The running version 1.111.0 is unaffected.", actions: button({ label: "Review", size: "sm", href: "#/admin/updates" }) })}
    <div class="grid grid-6">
      ${statPanel({ label: "Requests (24h)", value: "14.2", unit: "k", delta: "99.1% success", deltaTone: "ok" })}
      ${statPanel({ label: "Spend at list price (24h)", value: "$1,284" })}
      ${statPanel({ label: "Active users (24h)", value: "7", sub: "of 8 in Keycloak" })}
      ${statPanel({ label: "Accounts healthy", value: "7", unit: "/ 10", sub: "1 needs re-login" })}
      ${statPanel({ label: "Sticky hit rate", value: "93.4", unit: "%" })}
      ${statPanel({ label: "Failovers (24h)", value: "41", sub: "37 invisible to users" })}
    </div>
    <div class="grid grid-3">
      ${panel({ title: "Requests by outcome", span: "span-2", body: chart({ kind: "stacked", x, fmt: (v) => v.toFixed(0), series: [{ label: "success", color: "var(--ok)", data: series(96, 0, 120, 60, 0, 260) }, { label: "failed over", color: "var(--warn)", data: series(96, 0, 6, 6) }, { label: "error to client", color: "var(--danger)", data: series(96, 0, 1.5, 2) }] }) })}
      ${panel({ title: "Needs attention", flush: true, body: attention.length ? html`<ul class="list">${attention.map((a) => html`<li>${providerLogo(providers[a.provider])}<div class="grow"><a href="#/accounts/${a.id}" style="color:var(--text)">${a.label}</a>
        <div class="muted" style="font-size:var(--text-xs)">${userById(a.owner).name}</div></div>${status(a.status)}</li>`)}</ul>` : emptyState({ icon: "circle-check", title: "All accounts healthy" }) })}
    </div>
    <div class="grid grid-3">
      ${panel({ title: "Pool utilisation by provider", sub: "Current 5-hour windows", body: html`<div class="stack">${[["Anthropic", 46], ["ChatGPT (Codex)", 18], ["GitHub Copilot", 71], ["Gemini CLI", 33], ["Kimi Coding", 9]].map(([n, v]) => quotaBar({ label: n, right: `${v}%`, segments: [{ pct: v, kind: usageTone(v) }] }))}</div>` })}
      ${panel({ title: "Data sources", flush: true, actions: button({ label: "Catalog", size: "sm", variant: "ghost", href: "#/admin/catalog" }), body: html`<ul class="list">${catalog.sources.map((s) => html`<li><div class="grow"><div style="font-size:var(--text-sm)">${s.name}</div><div class="faint" style="font-size:var(--text-xs)">${s.role} · ${f.ago(s.lastMin)}</div></div>${status(s.status)}</li>`)}</ul>` })}
      ${panel({ title: "Gateway", body: kv([["LiteLLM", `${updates.running.version} (unmodified image)`], ["Image digest", html`<span class="mono">${updates.running.digest}</span>`], ["Running since", updates.running.since], ["Plugin hooks", html`${badge("4 of 4 loaded", "ok")}`],
        ["Catalog in LiteLLM", "1,873 models, registered 12m ago"], ["Keycloak", html`${badge("connected", "ok")}`]]),
        foot: html`<div class="row-between"><a href="#/admin/gateway">About the gateway console</a>${gwLink("logs/", "Request logs")}</div>` })}
    </div>
  </div>`;
}

/* ---------------- users & groups ---------------- */
export function users({ empty }) {
  const tab = state.ui.admUsersTab || "groups";
  return html`${pageHead({ title: "Groups and users", desc: "Groups are isolated tenants from Keycloak. Members see and share only inside their own group. Admins see every group.",
    actions: html`${button({ label: "Manage in Keycloak", icon: "external-link" })}${button({ label: "Sync now", icon: "refresh" })}` })}
  ${tabs([{ id: "groups", label: "Groups", count: groups.length }, { id: "users", label: "Users", count: USERS.length }], tab, "adm-users-tab")}
  ${tab === "users" ? panel({ flush: true, body: html`<div class="toolbar"><div class="input-affix" style="width:260px">${icon("search")}<label class="sr-only" for="u-q">Search users</label><input class="input" id="u-q" placeholder="Search by name or email"></div>
      ${select({ id: "u-g", label: "Filter by group", options: ["All groups", ...groups.map((g) => g.name)] })}<span class="grow"></span><span class="faint" style="font-size:var(--text-sm)">Synced from Keycloak 3 minutes ago</span></div>
    ${table({ caption: "Users", columns: [
      { label: "Name", render: (u) => html`<div class="row">${avatar(u.name, true)}<div class="cell-main"><span>${u.name}</span><small>${u.email}</small></div></div>` },
      { label: "Group", render: (u) => badge(u.group, "outline") },
      { label: "Role", render: (u) => (u.role === "admin" ? badge("Admin", "accent", "shield-lock") : html`<span class="muted">Member</span>`) },
      { label: "Accounts owned", align: "right", render: (u) => html`<span class="num">${accounts.filter((a) => a.owner === u.id).length}</span>` },
      { label: "Spend (7d)", align: "right", render: (u) => html`<span class="num">${f.usd(u.spend7d)}</span>` },
      { label: "Limit", render: (u) => u.limit === "Default" ? html`<span class="faint">Default (${policy.defaultUserCap})</span>` : u.limit },
      { label: "", align: "right", render: (u) => button({ label: "Edit limits", size: "sm", action: "adm-user-limit", attrs: `data-id="${u.id}"` }) }], rows: empty ? [] : USERS })}` })
  : html`<div class="stack">${alert({ tone: "info", title: "Each group is a separate tenant", body: "Members see only the people and accounts in their own group, and can ask for or give tokens only inside it. Create groups and move people in Keycloak." })}
    ${panel({ flush: true, body: table({ caption: "Groups", columns: [
      { label: "Group (Keycloak)", render: (g) => html`<div class="row">${icon("users-group")}<span class="mono">${g.name}</span></div>` },
      { label: "Spend (7d)", align: "right", render: (g) => html`<span class="num">${f.usd(g.spend7d)}</span>` },
      { label: "Members", align: "right", render: (g) => html`<span class="num">${g.members}</span>` },
      { label: "Accounts in group", align: "right", render: (g) => html`<span class="num">${g.accounts}</span>` },
      { label: "Group limit", render: (g) => g.id === "data-science" ? "$800 / week" : html`<span class="faint">none</span>` }], rows: groups }) })}</div>`}`;
}

const userLimit = (id) => { const u = userById(id); return drawer({ title: `Limits for ${u.name}`, sub: u.email, body: html`
  ${alert({ tone: "info", body: "Limits use the same units as sharing: a percent of each window on subscription accounts, and dollars or tokens on pay-per-token accounts." })}
  ${field({ id: "l-usd", label: "Spend cap across all shared accounts", hint: "At list price. Leave empty for the default.", control: html`<div class="input-group">${input({ id: "l-usd", value: u.limit.startsWith("$") ? u.limit.split(" ")[0].slice(1) : "", placeholder: policy.defaultUserCap, mono: true })}${select({ id: "l-per", label: "Cap period", options: ["per day", "per week", "per month"], value: "per week" })}</div>` })}
  ${field({ id: "l-pct", label: "Max share of any one subscription window", control: html`<div class="input-group">${input({ id: "l-pct", value: "20", type: "number" })}<span class="muted">%</span></div>` })}
  ${field({ id: "l-conc", label: "Parallel requests", control: input({ id: "l-conc", value: "6", type: "number" }) })}
  ${field({ id: "l-models", label: "Allowed models", hint: "Patterns allowed, for example anthropic/*", optional: true, control: input({ id: "l-models", placeholder: "All models", mono: true }) })}
  <h3>Current usage</h3>${quotaBar({ label: "This week", right: `${f.usd(u.spend7d)} of ${u.limit.startsWith("$") ? u.limit : policy.defaultUserCap}`, segments: [{ pct: Math.min(100, u.spend7d / 4), kind: usageTone(u.spend7d / 4) }] })}`,
  foot: html`${button({ label: "Cancel", action: "close-overlay" })}${button({ label: "Save limits", variant: "primary", action: "adm-saved" })}` }); };

/* ---------------- all accounts ---------------- */
export function accountsView({ empty }) {
  return html`${pageHead({ title: "All accounts", desc: "Every connected account, its owner, plan, quota and token health. Admins can pause sharing or ask an owner to sign in again." })}
  ${panel({ flush: true, body: html`<div class="toolbar"><div class="input-affix" style="width:240px">${icon("search")}<label class="sr-only" for="aa-q">Search accounts</label><input class="input" id="aa-q" placeholder="Search accounts"></div>
    ${select({ id: "aa-g", label: "Filter by group", options: ["All groups", ...groups.map((g) => g.name)] })}${select({ id: "aa-p", label: "Filter by provider", options: ["All providers", ...Object.values(providers).map((p) => p.name)] })}${select({ id: "aa-s", label: "Filter by status", options: ["Any status", "Active", "Needs re-login", "Expiring soon", "Cooldown"] })}${select({ id: "aa-plan", label: "Filter by plan", options: ["Any plan", "Subscription windows", "Monthly requests", "Pay per token", "Prepaid"] })}</div>
  ${table({ caption: "All accounts", columns: [
    { label: "Account", render: (a) => html`<div class="row">${providerLogo(providers[a.provider])}<div class="cell-main"><a href="#/accounts/${a.id}" style="color:var(--text)">${a.label}</a><small>${a.identity}</small></div></div>` },
    { label: "Owner", render: (a) => userById(a.owner).name }, { label: "Group", render: (a) => badge(userById(a.owner).group, "outline") }, { label: "Plan", render: (a) => planBadge(a.plan) },
    { label: "Main window", render: (a) => html`<div style="min-width:160px">${a.windows ? quotaBar({ right: `${f.pct(a.windows[0].used)}`, segments: [{ pct: a.windows[0].used, kind: usageTone(a.windows[0].used) }] }) : quotaBar({ right: f.pct((a.budget.used / a.budget.cap) * 100), segments: [{ pct: (a.budget.used / a.budget.cap) * 100, kind: usageTone((a.budget.used / a.budget.cap) * 100) }] })}</div>` },
    { label: "Token", render: (a) => a.tokenExpiresMin == null ? html`<span class="faint">API key</span>` : a.tokenExpiresMin < 0 ? html`<span class="danger">expired</span>` : html`<span class="num">${f.duration(a.tokenExpiresMin)}</span>` },
    { label: "Status", render: (a) => status(a.status) },
    { label: "", align: "right", render: (a) => html`<div class="pop">${button({ icon: "dots-vertical", size: "sm", variant: "ghost", title: `Actions for ${a.label}`, action: "adm-acct-menu", attrs: `data-id="${a.id}"` })}
      ${state.ui.admMenu === a.id ? html`<div class="menu" style="right:0;top:32px" role="menu"><a href="#/accounts/${a.id}" role="menuitem">${icon("eye", "icon-sm")}Open</a><button role="menuitem" data-action="adm-notify">${icon("bell", "icon-sm")}Ask owner to sign in</button>
        <button role="menuitem" data-action="adm-notify">${icon("player-pause", "icon-sm")}Pause sharing</button><button role="menuitem" data-action="adm-notify">${icon("refresh", "icon-sm")}Refresh token now</button><hr><button role="menuitem" data-action="adm-notify" class="danger">${icon("unlink", "icon-sm")}Disconnect</button></div>` : ""}</div>` }],
    rows: empty ? [] : accounts, empty: emptyState({ icon: "database", title: "No accounts connected", body: "Members connect accounts from the desktop app." }) })}` })}`;
}

/* ---------------- sharing & limits ---------------- */
export function policies() {
  const pct = (id, v) => html`<div class="input-group">${input({ id, value: v, type: "number" })}<span class="muted">%</span></div>`;
  return html`${pageHead({ title: "Sharing and limits", desc: "Bounds for every group. Owners pick how much others may use of their own accounts, within these rules." })}
  <div class="grid grid-2">
    ${panel({ title: "Subscription accounts", sub: "Percent of the tokens in each window (5-hour, weekly…)", body: html`<div class="stack">
      ${field({ id: "p-max", label: "Owners can let others use up to", hint: "Every owner always keeps at least 20% for themselves.", control: pct("p-max", 80) })}
      ${field({ id: "p-def", label: "New accounts: others stop at", hint: "Owners can change it. A new account is only shared once the owner turns sharing on.", control: pct("p-def", 60) })}
      ${toggle({ id: "p-spare", label: "Owners may give away tokens they won't use before the reset", checked: true })}
      ${field({ id: "p-margin", label: "Safety margin for that", hint: "How much extra we keep for the owner when guessing what they still need.", control: pct("p-margin", 25) })}</div>`,
      foot: html`<div class="row" style="justify-content:flex-end">${button({ label: "Save", variant: "primary", action: "adm-saved" })}</div>` })}
    ${panel({ title: "Asking for tokens", body: html`<div class="stack">
      ${field({ id: "p-maxg", label: "Biggest gift to one person", hint: "Gifts renew with every window and come out of the part others may use.", control: pct("p-maxg", 50) })}
      ${field({ id: "p-exp", label: "Unanswered asks expire after", control: select({ id: "p-exp", options: ["3 days", "7 days", "14 days"], value: "7 days" }) })}
      ${toggle({ id: "p-names", label: "Show the group who used a shared account", checked: true })}</div>`,
      foot: html`<div class="row" style="justify-content:flex-end">${button({ label: "Save", variant: "primary", action: "adm-saved" })}</div>` })}
    ${panel({ title: "Pay-per-token and prepaid accounts", sub: "Money or tokens instead of percent", body: html`<div class="stack">
      ${field({ id: "p-unit", label: "Count in", control: segmented([{ id: "usd", label: "Dollars" }, { id: "tokens", label: "Tokens" }], "usd", "noop", "Count in") })}
      ${field({ id: "p-cap", label: "New accounts: others can spend up to", control: html`<div class="input-group">${input({ id: "p-cap", value: "50", mono: true })}${select({ id: "p-per", label: "Period", options: ["per day", "per week", "per month"], value: "per week" })}</div>` })}
      ${field({ id: "p-user", label: "One person can spend at most", hint: "Across all shared accounts, at list price.", control: input({ id: "p-user", value: policy.defaultUserCap, mono: true }) })}</div>`,
      foot: html`<div class="row" style="justify-content:flex-end">${button({ label: "Save", variant: "primary", action: "adm-saved" })}</div>` })}
    ${panel({ title: "Per provider", sub: "Lower the limit for a provider whose terms are stricter", flush: true, body: table({ caption: "Limits per provider", columns: [
      { label: "Provider", render: (r) => providers[r[0]].name }, { label: "Others can use up to", align: "right", render: (r) => html`<span class="num">${r[1]}%</span>` },
      { label: "", align: "right", render: () => button({ label: "Edit", size: "sm", variant: "ghost" }) }], rows: policy.providerCeilings }), foot: button({ label: "Add provider limit", icon: "plus", size: "sm" }) })}
  </div>`;
}

/* ---------------- model catalog ---------------- */
export function catalogView() {
  return html`${pageHead({ title: "Model catalog", desc: "Model metadata is fetched hourly, checked, and registered into LiteLLM while it runs. New models route right away; no gateway update is needed.",
    actions: button({ label: "Scan now", icon: "refresh", variant: "primary", action: "adm-scan" }) })}
  <div class="stack">
    ${panel({ title: "Sources", flush: true, body: table({ caption: "Catalog sources", columns: [
      { label: "Source", render: (s) => html`<div class="cell-main"><span>${s.name}</span><small>${s.role}</small></div>` }, { label: "Status", render: (s) => status(s.status) },
      { label: "Models", align: "right", render: (s) => html`<span class="num">${f.int(s.models)}</span>` }, { label: "Last fetch", render: (s) => f.ago(s.lastMin) }, { label: "Next", key: "next" },
      { label: "Last result", render: (s) => html`<span class="${s.status === "degraded" ? "warn" : "muted"}">${s.changes}</span>` }], rows: catalog.sources }) })}
    <div class="grid grid-2">
      ${panel({ title: "Recent changes", flush: true, body: html`<ul class="list">${catalog.changes.map((c) => html`<li>${badge(c.type, c.type === "added" ? "ok" : c.type === "removed" ? "danger" : "info")}
        <div class="grow"><div class="mono" style="font-size:var(--text-sm)">${c.model}</div><div class="muted" style="font-size:var(--text-xs)">${c.detail}</div></div><span class="faint" style="font-size:var(--text-xs)">${f.ago(c.min)}</span></li>`)}</ul>` })}
      <div class="stack">
        ${panel({ title: "Models without metadata", sub: "Routable through the wildcard, waiting for a source", flush: true, body: table({ caption: "Unknown models", columns: [
          { label: "Model", render: (u) => html`<span class="mono" style="font-size:var(--text-xs)">${u.model}</span>` }, { label: "First seen", render: (u) => f.ago(u.firstSeenMin) },
          { label: "Requests", align: "right", render: (u) => html`<span class="num">${u.requests}</span>` }, { label: "", align: "right", render: () => button({ label: "Add manually", size: "sm" }) }], rows: catalog.unknown }) })}
        ${panel({ title: "Fetch rules", body: kv([["Interval", "hourly, with jitter; Artificial Analysis daily"], ["Validation", "valid JSON, expected schema, no mass removal (> 5%)"], ["On failure", "keep last good copy, notify admins"],
          ["Merge", "add and update fields; never delete LiteLLM-only details"], ["Price used for billing", "the registered value, same as displayed"]]) })}
      </div>
    </div>
    ${panel({ title: "Artificial Analysis mapping", sub: "Benchmark ids matched to catalog models. Unmatched ones are flagged, never guessed.", flush: true, body: table({ caption: "AA mapping", columns: [
      { label: "Artificial Analysis model", key: "aa" }, { label: "Catalog model", render: (r) => r.model ? html`<span class="mono">${r.model}</span>` : html`<span class="warn">unmatched</span>` }, { label: "Match", render: (r) => badge(r.how, r.how === "manual" ? "info" : r.how === "none" ? "warn" : "ok") },
      { label: "", align: "right", render: (r) => button({ label: r.model ? "Change" : "Map", size: "sm", variant: "ghost" }) }],
      rows: [{ aa: "Claude Sonnet 5.5", model: "anthropic/claude-sonnet-5-5", how: "automatic" }, { aa: "GPT-6.1 Sol (high)", model: "openai/gpt-6.1-sol", how: "manual" }, { aa: "Gemini 4 Hydrogen", model: "google/gemini-4-hydrogen", how: "automatic" }, { aa: "Kimi K3.1 Pro (thinking)", model: null, how: "none" }] }),
      foot: html`<span class="attribution">Benchmark data by <a href="https://artificialanalysis.ai/" target="_blank" rel="noopener">Artificial Analysis</a>, free API, attribution required.</span>` })}
  </div>`;
}

/* ---------------- routing ---------------- */
export function routingView() {
  return html`${pageHead({ title: "Routing", desc: "How requests pick an account: conversation pins first, then the account with the most room. Failover only happens before the first token reaches the client." })}
  <div class="stack">
    <div class="grid grid-4">${statPanel({ label: "Sticky hit rate (24h)", value: routing.sticky.hitRate, unit: "%" })}${statPanel({ label: "Active pins", value: routing.sticky.pins, sub: "1 h sliding lifetime" })}
      ${statPanel({ label: "Accounts cooling down", value: routing.cooldowns.length })}${statPanel({ label: "Retries per request", value: "max 3", sub: "then next fallback model" })}</div>
    <div class="grid grid-2">
      ${panel({ title: "Why pins broke (24h)", sub: "Every break loses the prompt cache", body: barList(routing.sticky.breaks.map(([label, value]) => ({ label, value }))) })}
      ${panel({ title: "Cooldowns now", flush: true, body: table({ caption: "Cooldowns", columns: [
        { label: "Account", render: (c) => html`<a href="#/accounts/${c.account}">${accounts.find((a) => a.id === c.account).label}</a>` }, { label: "Model", render: (c) => html`<span class="mono">${c.model === "*" ? "all models" : c.model}</span>` },
        { label: "Ends in", render: (c) => (c.untilMin < 1 ? "under a minute" : f.duration(c.untilMin)) }, { label: "Reason", render: (c) => html`<span class="muted">${c.reason}</span>` },
        { label: "", align: "right", render: () => button({ label: "Clear", size: "sm", variant: "ghost" }) }], rows: routing.cooldowns }) })}
    </div>
    ${panel({ title: "Model aliases and fallbacks", sub: "Managed in the gateway console. Shown here read-only.", flush: true, actions: gwLink("models-and-endpoints/", "Edit in gateway console"), body: table({ caption: "Aliases", columns: [
      { label: "Alias", render: (r) => html`<span class="mono">${r.alias}</span>` }, { label: "Tried in order", render: (r) => html`<span class="row wrap">${r.targets.map((t, i) => html`${i ? icon("chevron-right", "icon-sm faint") : ""}<span class="mono" style="font-size:var(--text-xs)">${t}</span>`)}</span>` },
      ], rows: routing.aliases }) })}
    ${panel({ title: "Error handling", body: kv([["auth (401, 403)", "refresh once, then mark needs re-login and notify the owner"], ["quota (429, 402)", "cool down this account and model until the provider's reset time"], ["overloaded (529, 503)", "15 s cooldown, fail over"], ["other 5xx, network", "10 s cooldown, fail over"], ["request (400, 404, 413, 422)", "no cooldown, no failover; returned to the client as is"]]) })}
  </div>`;
}

/* ---------------- gateway console (LiteLLM admin site) ---------------- */
const GW_AREAS = [
  ["logs/", "Request logs", "activity", "Every request with status, cost, latency, model and key. Live tail and filters."],
  ["usage/", "Spend and usage", "chart-bar", "Spend per key, team and model, down to single days."],
  ["models-and-endpoints/", "Models and endpoints", "server", "Deployments, health checks, aliases and fallbacks."],
  ["guardrails/", "Guardrails", "shield-check", "Content checks before and after a model call."],
  ["mcp-servers/", "MCP servers", "plug", "Tool servers that models may call through the gateway."],
  ["playground/", "Playground", "player-play", "Try a model or key straight from the browser."],
  ["caching/", "Response cache", "database", "Cache settings and hit rate."],
];
const OWNERS = [
  ["People and groups", "Keycloak", "Shown there read-only"], ["API keys", "KeyConnect (API access)", "Changes made there are put back"],
  ["Limits, budgets and sharing", "KeyConnect", "Changes made there are put back"], ["Accounts and the model list", "KeyConnect", "Registered there by KeyConnect"],
  ["Aliases and fallbacks", "Gateway console", "KeyConnect only reads them"], ["Guardrails, MCP servers, cache", "Gateway console", "KeyConnect doesn't touch them"],
  ["Request logs and spend detail", "Gateway console", "KeyConnect metrics show the summaries"],
];
export function gatewayView() {
  return html`${pageHead({ title: "Gateway console", desc: "The gateway's own admin site, for request-level detail and gateway features. It opens in a new tab on this domain, signed in with your Keycloak account. Admins only; members never see it.",
    actions: gwLink("home/", "Open gateway console", { size: "", variant: "primary" }) })}
  <div class="stack">
    <div class="grid grid-3">${GW_AREAS.map(([path, title, ic, desc]) => html`<a class="gw-card" href="${GATEWAY}${path}" target="_blank" rel="noopener">
      <span class="row" style="gap:var(--space-2)">${icon(ic)}<strong>${title}</strong>${icon("external-link", "icon-sm faint")}</span><span class="muted">${desc}</span><span class="sr-only">(gateway console, opens in a new tab)</span></a>`)}</div>
    <div class="grid grid-3">
      ${panel({ title: "Who manages what", sub: "One owner per thing, so the two consoles never fight", span: "span-2", flush: true, body: table({ caption: "Who manages what", columns: [
        { label: "What", key: 0, render: (r) => r[0] }, { label: "Managed in", render: (r) => r[1] === "Gateway console" ? badge("Gateway console", "info") : badge(r[1], "outline") }, { label: "In the other place", render: (r) => html`<span class="muted">${r[2]}</span>` }], rows: OWNERS }) })}
      ${panel({ title: "Sync", body: html`<div class="stack">${kv([["Last sync", "2 min ago"], ["Put back (24 h)", "1 change"], ["Next sync", "every 5 min and after every change here"]])}
        <div class="note-box"><strong>Yesterday 16:40</strong><span class="muted">Budget of key "CI evaluation runner" was changed to $50 in the gateway console. Put back to $20 / week, the value set in KeyConnect.</span></div></div>`,
        foot: html`<div class="row" style="justify-content:flex-end">${button({ label: "Sync now", icon: "refresh", size: "sm", action: "adm-sync" })}</div>` })}
    </div>
    <div class="grid grid-3">
      ${panel({ title: "What opens", sub: "Its own pages and look, not KeyConnect's", span: "span-2", body: html`<figure class="gw-shot"><img src="assets/gateway-console.png" width="1080" height="300" alt="Gateway console request logs page: a table of requests with time, status, cost, duration, model and tokens."></figure>` })}
      ${panel({ title: "Access", body: html`<div class="stack">${kv([["Role", html`<span class="mono">keyconnect-admin</span>`], ["Admins now", "3"], ["Free sign-in seats", "5"]])}
        ${alert({ tone: "info", body: "A sixth admin would need a paid gateway licence. Keep the admin role small; everyone else uses this web client." })}</div>` })}
    </div>
  </div>`;
}

/* ---------------- updates ---------------- */
export function updatesView() {
  const a = updates.available;
  const passed = a.checks.reduce((t, c) => t + c[2], 0), total = a.checks.reduce((t, c) => t + c[1], 0);
  return html`${pageHead({ title: "Gateway updates", desc: "LiteLLM runs as the official image, never modified. New releases are tested in CI; you apply them here. Model data does not need an update." })}
  <div class="stack">
    <div class="grid grid-2">
      ${panel({ title: "Running", body: kv([["LiteLLM", updates.running.version], ["Image", html`<span class="mono">${updates.running.digest}</span>`], ["Since", updates.running.since], ["Previous image", "1.110.4, kept for rollback"]]),
        foot: button({ label: "Roll back to 1.110.4", icon: "arrow-back-up", size: "sm", action: "adm-rollback" }) })}
      ${panel({ title: `Available: ${a.version}`, sub: `Published ${a.published} · no database migration`, body: html`<div class="stack">
        ${quotaBar({ label: "CI checks", right: `${f.int(passed)} of ${f.int(total)} passed`, segments: [{ pct: (passed / total) * 100, kind: passed === total ? "me" : "warn" }] })}
        <ul class="list" style="margin:0 calc(-1 * var(--space-4))">${a.checks.map(([n, t, p]) => html`<li>${p === t ? icon("circle-check", "ok") : icon("circle-x", "danger")}<span class="grow" style="font-size:var(--text-sm)">${n}</span><span class="num muted">${p}/${t}</span></li>`)}</ul>
        ${alert({ tone: "danger", title: "Blocked by a failing check", body: html`<span class="mono" style="font-size:var(--text-xs)">${a.failing}</span>` })}</div>`,
        foot: html`<div class="row-between"><a href="#">View CI run</a>${button({ label: "Apply update", variant: "primary", disabled: true, title: "Blocked until all checks pass" })}</div>` })}
    </div>
    ${panel({ title: "How an update is applied", body: html`<ol class="stack" style="padding-left:var(--space-5);margin:0;font-size:var(--text-sm)"><li>The new image starts next to the running one.</li><li>Health and smoke checks run against it (auth, a streamed request, plugin hooks).</li>
      <li>Traffic switches; the old container finishes its running answers, then stops.</li><li>If a check fails, traffic stays on the current version. Nothing to do.</li></ol>` })}
    ${panel({ title: "History", flush: true, body: table({ caption: "Update history", columns: [{ label: "Version", render: (h) => html`<span class="mono">${h.version}</span>` }, { label: "Date", key: "date" },
      { label: "Result", render: (h) => (h.result === "applied" ? badge("Applied", "ok") : badge("Rolled back", "warn")) }, { label: "By", key: "by" }, { label: "Note", render: (h) => html`<span class="muted">${h.note || ""}</span>` }], rows: updates.history }) })}
  </div>`;
}

/* ---------------- audit ---------------- */
export function auditView({ empty }) {
  return html`${pageHead({ title: "Audit log", desc: "Every change to sharing, limits, groups, accounts and the gateway, with who made it.", actions: button({ label: "Export CSV", icon: "download" }) })}
  ${panel({ flush: true, body: html`<div class="toolbar">${select({ id: "au-a", label: "Filter by person", options: ["Anyone", ...USERS.map((u) => u.name), "system"] })}${select({ id: "au-t", label: "Filter by change type", options: ["All changes", "Sharing", "Limits", "Visibility", "Accounts", "Gateway"] })}</div>
  ${table({ caption: "Audit log", columns: [{ label: "When", render: (r) => f.ago(r.min) }, { label: "Who", render: (r) => r.actor === "system" ? badge("system", "outline") : html`<div class="row">${avatar(r.actor, true)}${r.actor}</div>` },
    { label: "Change", key: "action" }, { label: "Detail", render: (r) => html`<span class="mono" style="font-size:var(--text-xs)">${r.target}</span>` }], rows: empty ? [] : audit,
    empty: emptyState({ icon: "history", title: "No changes recorded yet" }) })}` })}`;
}

/* ---------------- system settings ---------------- */
export function settingsView() {
  return html`${pageHead({ title: "System settings", desc: "Connections to Keycloak, the metrics service and the data sources. Secrets are stored encrypted and never shown again." })}
  <div class="grid grid-2">
    ${panel({ title: "Keycloak", body: html`<div class="stack">${field({ id: "kc-url", label: "Issuer URL", control: input({ id: "kc-url", value: "https://keyconnect.example.com/auth/realms/keyconnect", mono: true }) })}
      ${field({ id: "kc-client", label: "Client id", control: input({ id: "kc-client", value: "keyconnect", mono: true }) })}${field({ id: "kc-admin", label: "Admin role", hint: "Members with this realm role get the admin console.", control: input({ id: "kc-admin", value: "keyconnect-admin", mono: true }) })}</div>`,
      foot: html`<div class="row-between">${badge("Connected", "ok", "circle-check")}${button({ label: "Test connection", size: "sm" })}</div>` })}
    ${panel({ title: "Metrics", body: html`<div class="stack">${field({ id: "gf-url", label: "Metrics URL", control: input({ id: "gf-url", value: "https://keyconnect.example.com/metrics", mono: true }) })}
      ${kv([["Login", "Keycloak (same realm)"], ["User dashboards", "KeyConnect KPI API only, scoped per user"], ["Admin dashboards", "Prometheus + KPI API"]])}</div>`, foot: html`<div class="row-between">${badge("Provisioned", "ok", "circle-check")}${button({ label: "Re-provision dashboards", size: "sm" })}</div>` })}
    ${panel({ title: "Gateway console", body: html`<div class="stack">${kv([["Address", html`<span class="mono">/gateway/</span> on this domain`], ["Sign-in", "Keycloak single sign-on"], ["Who can open it", html`Role <span class="mono">keyconnect-admin</span>, checked by the proxy before the page loads`], ["Seats", "3 of 5 free sign-in seats used"]])}</div>`,
      foot: html`<div class="row-between"><a href="#/admin/gateway">Who manages what</a>${gwLink("home/", "Open")}</div>` })}
    ${panel({ title: "Artificial Analysis", body: html`<div class="stack">${field({ id: "aa-key", label: "API key", hint: "Free tier, 100 requests a day. KeyConnect uses one per day.", control: input({ id: "aa-key", value: "aa_••••••••••3f1c", mono: true }) })}${toggle({ id: "aa-on", label: "Show benchmarks to users", checked: true })}</div>` })}
    ${panel({ title: "Notifications", body: html`<div class="stack">${toggle({ id: "nt-admin", label: "Notify admins when a gateway update is blocked", checked: true })}${toggle({ id: "nt-src", label: "Notify admins when a data source fails twice", checked: true })}
      ${toggle({ id: "nt-reauth", label: "Copy re-login alerts to admins after 24 h", checked: true })}</div>` })}
  </div>`;
}

export const actions = {
  "adm-sync": () => toast("Synced", "Nothing to put back.", "circle-check"),
  "adm-users-tab": (el) => { state.ui.admUsersTab = el.dataset.value; render(); },
  "adm-user-limit": (el) => openOverlay(() => userLimit(el.dataset.id)),
  "adm-saved": () => { closeOverlay(); toast("Saved", "Recorded in the audit log.", "circle-check"); },
  "adm-acct-menu": (el) => { state.ui.admMenu = state.ui.admMenu === el.dataset.id ? null : el.dataset.id; render(); },
  "adm-notify": () => { state.ui.admMenu = null; toast("Done", "The owner was notified.", "bell"); },
  "adm-scan": () => toast("Catalog scan started", "Results appear here in about 20 seconds.", "refresh"),
  "adm-rollback": () => openOverlay(() => modal({ title: "Roll back to LiteLLM 1.110.4?", body: html`<p>The previous image starts next to the current one; traffic switches once it is healthy. Running answers finish first. No data is lost because the gateway keeps no state of its own.</p>`,
    foot: html`${button({ label: "Cancel", action: "close-overlay" })}${button({ label: "Roll back", variant: "danger", action: "adm-saved" })}` })),
  noop: () => {},
};
