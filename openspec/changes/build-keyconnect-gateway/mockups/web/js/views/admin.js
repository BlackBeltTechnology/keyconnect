// Admin console (Keycloak admin role): sees everything, configures everything.
import { html, raw } from "../lib/html.js";
import { chart, gauge, barList } from "../lib/charts.js";
import * as f from "../lib/format.js";
import { icon, button, badge, panel, statPanel, quotaBar, usageTone, table, tabs, segmented, field, input, select, toggle, alert, emptyState,
  kv, pageHead, modal, drawer, status, planBadge, providerLogo, avatar, gwLink, GATEWAY } from "../components/ui.js";
import { users as USERS, groups, accounts, providers, userById, catalog, updates, audit, routing, policy, series, timeAxis } from "../data/mock.js";
import { state, render, openOverlay, closeOverlay, toast } from "../app.js";

/* ---------------- all accounts ---------------- */
export function accountsView({ empty }) {
  const n = (st) => accounts.filter((a) => a.status === st).length;
  return html`${pageHead({ title: "Accounts", desc: "Every connected subscription and key, its owner, quota and sign-in health. Traffic, spend and request logs are in the gateway console." })}
  <div class="grid grid-4" style="margin-bottom:var(--space-4)">${statPanel({ label: "Healthy", value: accounts.length - n("needs_reauth") - n("expiring") - n("cooldown"), unit: `/ ${accounts.length}` })}
    ${statPanel({ label: "Need to sign in again", value: n("needs_reauth"), sub: "Owner was notified" })}${statPanel({ label: "Sign-in expiring soon", value: n("expiring"), sub: "Refreshed automatically if possible" })}${statPanel({ label: "Cooling down", value: n("cooldown"), sub: "Hit a provider limit, back at its reset" })}</div>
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
  return html`${pageHead({ title: "Sharing rules", desc: "Bounds for every group. Owners pick how much others may use of their own accounts, within these rules." })}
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
  return html`${pageHead({ title: "Settings", desc: "Connections to Keycloak, the gateway console, the metrics service and the model sources. Secrets are stored encrypted and never shown again." })}
  <div class="grid grid-2">
    ${panel({ title: "Keycloak", body: html`<div class="stack">${field({ id: "kc-url", label: "Issuer URL", control: input({ id: "kc-url", value: "https://keyconnect.example.com/auth/realms/keyconnect", mono: true }) })}
      ${field({ id: "kc-client", label: "Client id", control: input({ id: "kc-client", value: "keyconnect", mono: true }) })}${field({ id: "kc-admin", label: "Admin role", hint: "Members with this realm role get the admin console.", control: input({ id: "kc-admin", value: "keyconnect-admin", mono: true }) })}</div>`,
      foot: html`<div class="row-between">${badge("Connected", "ok", "circle-check")}${button({ label: "Test connection", size: "sm" })}</div>` })}
    ${panel({ title: "Metrics", body: html`<div class="stack">${field({ id: "gf-url", label: "Metrics URL", control: input({ id: "gf-url", value: "https://keyconnect.example.com/metrics", mono: true }) })}
      ${kv([["Login", "Keycloak (same realm)"], ["User dashboards", "KeyConnect KPI API only, scoped per user"], ["Admin dashboards", "Prometheus + KPI API"]])}</div>`, foot: html`<div class="row-between">${badge("Provisioned", "ok", "circle-check")}${button({ label: "Re-provision dashboards", size: "sm" })}</div>` })}
    ${panel({ title: "Gateway console", sub: "The gateway's own admin site: request logs, spend detail, guardrails, MCP servers, playground", body: html`<div class="stack">${kv([["Address", html`<span class="mono">gateway.keyconnect.example.com</span>`], ["Sign-in", "Keycloak, admin role only (3 of 5 free seats)"], ["Last sync", "2 min ago · 1 change put back today"]])}
      <p class="muted" style="font-size:var(--text-sm)">People, keys, limits, sharing, accounts and the model list are managed here; changes to them made in the gateway console are put back. Aliases, fallbacks, guardrails, MCP servers and cache are managed there.</p></div>`,
      foot: html`<div class="row-between">${button({ label: "Sync now", icon: "refresh", size: "sm", action: "adm-sync" })}${gwLink("", "Open")}</div>` })}
    ${panel({ title: "Model sources", sub: "Fetched hourly, checked, then handed to the gateway as its model map", flush: true, body: html`<ul class="list">${catalog.sources.map((x) => html`<li><div class="grow"><div style="font-size:var(--text-sm)">${x.name}</div><div class="faint" style="font-size:var(--text-xs)">${x.role} · ${f.ago(x.lastMin)}</div></div>${status(x.status)}</li>`)}</ul>`,
      foot: html`<div class="row-between"><span class="muted" style="font-size:var(--text-sm)">1,873 models · ${catalog.unmatched?.length ?? 2} without a price yet</span>${gwLink("models-and-endpoints/", "Models in gateway console")}</div>` })}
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
