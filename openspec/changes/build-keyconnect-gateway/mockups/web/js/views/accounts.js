// Accounts: list, account detail (quota, sharing editor per plan type, guests, token health), connect wizard.
import { html } from "../lib/html.js";
import { chart, gauge } from "../lib/charts.js";
import * as f from "../lib/format.js";
import { icon, button, badge, panel, statPanel, quotaBar, usageTone, table, tabs, segmented, field, input, select, toggle, alert, emptyState,
  kv, pageHead, modal, status, planBadge, providerLogo, avatar, steps, copyable } from "../components/ui.js";
import { me, accounts, providers, users, groups, userById, accountById, series, timeAxis, policy } from "../data/mock.js";
import { state, render, openOverlay, closeOverlay, toast } from "../app.js";
import { myCapacity, reserveOf } from "./user.js";

const ownerName = (a) => (a.owner === me.id ? "You" : userById(a.owner).name);
const subjectName = (g) => (g.type === "group" ? `Group: ${g.subject}` : userById(g.subject).name);

function capacityCell(a) {
  if (a.windows) {
    return html`<div class="stack" style="gap:var(--space-2);min-width:220px">${a.windows.map((w) => quotaBar({ label: w.label, right: `${f.pct(w.used)} used`,
      segments: [{ pct: w.split.owner, kind: "owner", label: "Owner" }, { pct: w.split.grant, kind: "grant", label: "Grants" }, { pct: w.split.public, kind: "public", label: "Public" }],
      aria: `${a.label} ${w.label}` }))}</div>`;
  }
  const b = a.budget; const used = (b.used / b.cap) * 100;
  return html`<div style="min-width:220px">${quotaBar({ label: b.period === "balance" ? "Prepaid balance" : `Budget per ${b.period}`, right: b.unit === "usd" ? `${f.usd(b.used)} of ${f.usd(b.cap)}` : `${f.tokens(b.used)} of ${f.tokens(b.cap)}`,
    segments: [{ pct: used, kind: usageTone(used) }] })}</div>`;
}

const shareSummary = (a) => {
  const s = a.share;
  if (s.mode === "percent") return s.public || s.grants.length ? html`<div class="cell-main"><span>${s.public}% public</span><small>${s.grants.length ? s.grants.map((g) => `${g.pct}% ${g.type === "group" ? g.subject : userById(g.subject).name.split(" ")[0]}`).join(", ") : "no named grants"}</small></div>` : badge("Private", "outline", "lock");
  return html`<div class="cell-main"><span>${s.mode === "usd" ? f.usd(s.public) : `${f.tokens(s.public)} tokens`} public / ${s.period}</span><small>${s.grants.length ? `${s.grants.length} group grant` : "no named grants"}</small></div>`;
};

/* ---------------- list ---------------- */
export function list({ empty }) {
  const tab = state.ui.acctTab || "mine";
  const rows = empty ? [] : accounts.filter((a) => (tab === "mine" ? a.owner === me.id : tab === "shared" ? a.owner !== me.id && myCapacity(a).pct > 0 : true));
  return html`${pageHead({ title: "Accounts", desc: "Subscription and API accounts. Owners decide how much of each account others may use. Quota is read live from the providers.",
    actions: button({ label: "Connect account", icon: "plus", variant: "primary", href: "#/accounts/new" }) })}
  ${tabs([{ id: "mine", label: "My accounts", count: accounts.filter((a) => a.owner === me.id).length }, { id: "shared", label: "Shared with me", count: accounts.filter((a) => a.owner !== me.id && myCapacity(a).pct > 0).length }, { id: "all", label: "All accounts", count: accounts.length }], tab, "acct-tab")}
  <div class="row wrap" style="gap:var(--space-4);margin-bottom:var(--space-3);font-size:var(--text-xs)" aria-hidden="true">
    <span class="row"><span class="quota-seg owner" style="width:12px;height:6px;border-radius:2px"></span>Owner use</span><span class="row"><span class="quota-seg grant" style="width:12px;height:6px;border-radius:2px"></span>Named grants</span><span class="row"><span class="quota-seg public" style="width:12px;height:6px;border-radius:2px"></span>Public share use</span></div>
  ${panel({ flush: true, body: table({ caption: "Accounts", columns: [
    { label: "Account", render: (a) => html`<div class="row">${providerLogo(providers[a.provider])}<div class="cell-main"><a href="#/accounts/${a.id}" style="color:var(--text)">${a.label}</a><small>${providers[a.provider].name} · ${a.identity}</small></div></div>` },
    { label: "Owner", render: ownerName }, { label: "Plan", render: (a) => planBadge(a.plan) },
    { label: "Usage", render: capacityCell }, { label: "Sharing", render: shareSummary },
    { label: "Status", render: (a) => status(a.status) },
    { label: "", align: "right", render: (a) => a.status === "needs_reauth" && a.owner === me.id ? button({ label: "Sign in again", size: "sm", variant: "primary", action: "reauth" }) : button({ icon: "chevron-right", size: "sm", variant: "ghost", title: `Open ${a.label}`, href: `#/accounts/${a.id}` }) }],
    rows: rows.map((a) => ({ ...a, _href: `#/accounts/${a.id}` })),
    empty: tab === "mine" ? emptyState({ icon: "plug", title: "You have not connected an account", body: "Connect a Claude, ChatGPT, Copilot or API key account. You decide later whether to share any of it.", action: button({ label: "Connect account", icon: "plus", variant: "primary", href: "#/accounts/new" }) })
      : emptyState({ icon: "share", title: "Nothing is shared with you yet", body: "When a teammate shares part of an account publicly or with one of your groups, it shows up here." }) }) })}`;
}

/* ---------------- detail ---------------- */
export function detail({ id }) {
  const a = accountById(id);
  if (!a) return emptyState({ icon: "alert-circle", title: "Account not found", body: "It may have been disconnected by its owner.", action: button({ label: "Back to accounts", href: "#/accounts" }) });
  const tab = state.ui[`acct-${id}`] || "overview";
  const mine = a.owner === me.id || state.role === "admin";
  return html`<header class="page-head"><div class="row" style="gap:var(--space-3)">${providerLogo(providers[a.provider])}<div><h1>${a.label}</h1>
    <p>${providers[a.provider].name} · ${a.identity} · owned by ${ownerName(a)}</p></div></div>
    <div class="row wrap">${planBadge(a.plan)}${status(a.status)}${a.status === "needs_reauth" && mine ? button({ label: "Sign in again", icon: "login", variant: "primary", action: "reauth" }) : ""}</div></header>
  ${a.warning ? html`<div style="margin-bottom:var(--space-4)">${alert({ tone: a.status === "needs_reauth" ? "danger" : "warn", title: a.status === "needs_reauth" ? "Sharing is paused until the owner signs in again" : "Token needs attention", body: a.warning })}</div>` : ""}
  ${a.cooldown ? html`<div style="margin-bottom:var(--space-4)">${alert({ tone: "warn", title: `Cooling down on ${a.cooldown.model} for ${f.duration(a.cooldown.untilMin)}`, body: `${a.cooldown.reason}. Requests for this model go to other accounts meanwhile.` })}</div>` : ""}
  ${tabs([{ id: "overview", label: "Overview" }, { id: "sharing", label: "Sharing" }, { id: "guests", label: "Who uses it" }, { id: "usage", label: "Usage" }, ...(mine ? [{ id: "settings", label: "Settings" }] : [])], tab, "acct-detail-tab")}
  ${{ overview: overviewTab, sharing: sharingTab, guests: guestsTab, usage: usageTab, settings: settingsTab }[tab](a, mine)}`;
}

function overviewTab(a) {
  const value = a.monthlyFee ? a.valueMonth / a.monthlyFee : null;
  return html`<div class="stack">
    <div class="grid grid-4">
      ${a.windows ? a.windows.map((w) => panel({ title: w.label, body: html`${gauge(w.used, { label: w.label })}<p class="muted" style="text-align:center;font-size:var(--text-sm)">${w.resetMin ? `Resets in ${f.duration(w.resetMin)}` : "Not reported"}</p>` }))
        : panel({ title: a.budget.period === "balance" ? "Balance used" : `Budget per ${a.budget.period}`, body: html`${gauge((a.budget.used / a.budget.cap) * 100, { label: "Budget" })}<p class="muted" style="text-align:center;font-size:var(--text-sm)">${a.budget.unit === "usd" ? `${f.usd(a.budget.used)} of ${f.usd(a.budget.cap)}` : `${f.tokens(a.budget.used)} of ${f.tokens(a.budget.cap)} tokens`}</p>` })}
      ${value ? statPanel({ label: "Value this month", value: `$${f.int(a.valueMonth)}`, sub: `${value.toFixed(1)}x the ${f.usd(a.monthlyFee, 0)} fee, at list price`, help: "What the same requests would cost on pay-per-token pricing." }) : statPanel({ label: "Spend this month", value: "$287.30", sub: "Billed by the provider" })}
      ${statPanel({ label: "Models available", value: a.models, sub: "Asked from the provider with this account's token, hourly" })}
    </div>
    <div class="grid grid-2">
      ${panel({ title: "Quota split", sub: "How the current window is used", body: a.windows ? html`<div class="stack">${a.windows.map((w) => quotaBar({ label: w.label, right: `${f.pct(w.used)} used`,
          segments: [{ pct: w.split.owner, kind: "owner", label: "Owner" }, { pct: w.split.grant, kind: "grant", label: "Grants" }, { pct: w.split.public, kind: "public", label: "Public" }],
          marker: 100 - reserveOf(a), meta: html`<span class="quota-key"><i class="sw owner"></i>Owner ${f.pct(w.split.owner)}<i class="sw grant"></i>Grants ${f.pct(w.split.grant)}<i class="sw public"></i>Public ${f.pct(w.split.public)}</span><span>Owner reserve from ${100 - reserveOf(a)}%</span>` }))}</div>`
        : html`<p class="muted">Pay-per-token accounts are limited by the caps on the Sharing tab, not by provider windows.</p>` })}
      ${panel({ title: "Token health", sub: "Refreshed by the server, never by your laptop", body: a.tokenExpiresMin == null ? html`<p class="muted">This account uses an API key. Nothing to refresh.</p>` : kv([
        ["Access token", a.tokenExpiresMin < 0 ? html`<span class="danger">expired ${f.duration(-a.tokenExpiresMin)} ago</span>` : `valid for ${f.duration(a.tokenExpiresMin)}`],
        ["Last refresh", f.ago(a.lastRefreshMin)], ["Next keep-alive refresh", a.status === "needs_reauth" ? "stopped, needs sign-in" : a.status === "expiring" ? "in 12m" : `in ${f.duration(Math.max(15, a.tokenExpiresMin * 0.8))}`],
        ["Refresh token rotation", "single refresh at a time, newest token adopted"], ["Stored", "encrypted on the server (AES-256-GCM)"]]) })}
    </div>
  </div>`;
}

/* ----- sharing editor: percent for subscriptions, USD or token cap for the rest ----- */
function sharingTab(a, mine) {
  const s = a.share;
  const editing = state.ui.shareDraft?.id === a.id ? state.ui.shareDraft : { id: a.id, ...structuredClone(s) };
  state.ui.shareDraft = editing;
  const isPercent = a.plan === "subscription_window" || a.plan === "subscription_requests";
  const ro = !mine;
  if (isPercent) {
    const grantsPct = editing.grants.reduce((t, g) => t + (g.pct || 0), 0);
    const reserve = 100 - editing.public - grantsPct;
    const invalid = reserve < policy.minReserve;
    return html`<div class="grid grid-3"><div class="span-2 stack">
      ${panel({ title: "Share of each window", sub: a.plan === "subscription_requests" ? "Percent of the monthly premium request allowance" : "Percent of every provider window (5-hour and weekly)", body: html`<div class="stack-lg">
        ${field({ id: "s-public", label: "Public share", hint: "Anyone in KeyConnect may use up to this much of each window.", control: html`<div class="row" style="gap:var(--space-4)">
          <input type="range" class="range" id="s-public" min="0" max="75" step="5" value="${editing.public}" data-action="share-public" ${ro ? "disabled" : ""} aria-describedby="s-public-hint">
          <output class="num" for="s-public" style="min-width:48px;text-align:right;font-size:var(--text-lg)">${editing.public}%</output></div>` })}
        <div class="stack"><div class="row-between"><span class="label">Named grants</span>${ro ? "" : button({ label: "Add grant", icon: "plus", size: "sm", action: "grant-add" })}</div>
          ${editing.grants.length ? html`<div class="stack" style="gap:var(--space-2)">${editing.grants.map((g, i) => html`<div class="row" style="padding:var(--space-2) var(--space-3);border:1px solid var(--border);border-radius:var(--radius-md)">
            ${g.type === "group" ? icon("users-group") : avatar(userById(g.subject).name, true)}<span class="grow">${subjectName(g)}</span>
            <label class="sr-only" for="g-${i}">Share for ${subjectName(g)}</label><input class="input num" id="g-${i}" style="width:84px;text-align:right" value="${g.pct}" ${ro ? "disabled" : ""}><span class="muted">%</span>
            ${ro ? "" : button({ icon: "x", size: "sm", variant: "ghost", title: `Remove grant for ${subjectName(g)}`, action: "grant-remove", attrs: `data-i="${i}"` })}</div>`)}</div>`
            : html`<p class="muted" style="font-size:var(--text-sm)">No named grants. Grants go to a Keycloak group or a person and are used before the public share.</p>`}</div>
        ${quotaBar({ label: "Resulting split of each window", right: `owner keeps ${reserve}%`, segments: [{ pct: grantsPct, kind: "grant", label: "Grants" }, { pct: editing.public, kind: "public", label: "Public" }, { pct: reserve, kind: "owner", label: "Owner reserve" }],
          meta: html`<span class="quota-key"><i class="sw grant"></i>Grants ${grantsPct}%<i class="sw public"></i>Public ${editing.public}%<i class="sw owner"></i>Owner only ${reserve}%</span><span>Admin minimum reserve ${policy.minReserve}%</span>` })}
        ${invalid ? alert({ tone: "danger", title: "Owner reserve too small", body: `Your admin requires at least ${policy.minReserve}% to stay with the owner. Lower the public share or the grants.` }) : ""}
        <div class="grid grid-2">${field({ id: "s-conc", label: "Parallel requests per guest", hint: "Keeps one guest from starving your own session.", control: input({ id: "s-conc", value: editing.guestConcurrency, type: "number", attrs: ro ? "disabled" : "" }) })}
          ${field({ id: "s-models", label: "Models guests may use", control: select({ id: "s-models", options: ["All models on this account", "Exclude the most expensive tier", "Only fast models"] }) })}</div>`,
        foot: ro ? html`<span class="muted">Only the owner and admins can change sharing.</span>` : html`<div class="row-between"><span class="muted">Changes apply to the next request.</span><div class="row">${button({ label: "Reset", action: "share-reset" })}${button({ label: "Save sharing", variant: "primary", action: "share-save", disabled: invalid })}</div></div>` })}
      </div>
      ${panel({ title: "How it works", body: html`<ul class="stack" style="padding-left:var(--space-4);margin:0;font-size:var(--text-sm)">
        <li>Your own requests may use the whole window.</li><li>Named grants are used first, then the public share.</li>
        <li>When the window reaches ${100 - reserve}%, guests are routed to other accounts. A running answer is never cut off.</li>
        <li>Shares are percentages because subscriptions have no per-token price. Usage is read from the provider every few minutes.</li></ul>` })}</div>`;
  }
  const unitUsd = editing.mode === "usd";
  const est = unitUsd ? `about ${f.tokens(editing.public / 2.1 * 1e6)} tokens` : `about ${f.usd((editing.public / 1e6) * 2.1)}`;
  return html`<div class="grid grid-3"><div class="span-2">${panel({ title: "Share of this account", sub: "Pay-per-token accounts share a cap per period", body: html`<div class="stack-lg">
    <div class="field"><span class="label" id="unit-l">Limit by</span>${segmented([{ id: "usd", label: "Dollars" }, { id: "tokens", label: "Tokens" }], editing.mode, "share-unit", "Limit by")}</div>
    <div class="grid grid-2">${field({ id: "s-amount", label: unitUsd ? "Public cap (USD)" : "Public cap (tokens)", hint: html`Same as ${est} at this account's recent model mix (estimate).`,
        control: input({ id: "s-amount", value: unitUsd ? editing.public : editing.public, mono: true, attrs: ro ? "disabled" : "" }) })}
      ${field({ id: "s-period", label: "Per", control: select({ id: "s-period", options: ["day", "week", "month"], value: editing.period }) })}</div>
    ${alert({ tone: "info", body: unitUsd ? "Dollar caps are exact: each request is priced from its real input, output and cache tokens." : "Token caps count raw tokens (input + output + cache). Expensive and cheap models count the same." })}
    <div class="stack"><span class="label">Named grants</span>${editing.grants.length ? editing.grants.map((g) => html`<div class="row" style="padding:var(--space-2) var(--space-3);border:1px solid var(--border);border-radius:var(--radius-md)">${icon("users-group")}<span class="grow">${subjectName(g)}</span><span class="num">${f.usd(g.usd)} / ${editing.period}</span></div>`) : html`<p class="muted">No named grants.</p>`}</div>`,
    foot: ro ? "" : html`<div class="row" style="justify-content:flex-end">${button({ label: "Save sharing", variant: "primary", action: "share-save" })}</div>` })}</div>
    ${panel({ title: "Conversion", body: html`<p class="muted" style="font-size:var(--text-sm)">Prices come from the live model catalog. Over the last 7 days this account averaged $2.10 per 1M tokens across ${a.models} models.</p>` })}</div>`;
}

function guestsTab(a) {
  const rows = users.filter((u) => u.id !== a.owner).slice(0, 5).map((u, i) => ({ u, req: [312, 188, 97, 40, 6][i], share: [7.2, 4.1, 2.0, 0.9, 0.1][i], via: i === 0 && a.share.grants[1] ? "Named grant" : i === 1 && a.share.grants[0] ? "Group grant" : "Public share", last: [3, 41, 180, 700, 2900][i] }));
  return panel({ title: "Who used this account", sub: "Current window. Visible to everyone unless an admin scopes your groups.", flush: true, body: table({ caption: "Guest usage", columns: [
    { label: "Person", render: (r) => html`<div class="row">${avatar(r.u.name, true)}<span>${r.u.name}</span></div>` }, { label: "Groups", render: (r) => html`<span class="muted">${r.u.groups.join(", ")}</span>` },
    { label: "Through", render: (r) => badge(r.via, r.via === "Public share" ? "outline" : "info") },
    { label: "Requests", align: "right", render: (r) => html`<span class="num">${r.req}</span>` }, { label: "Share of window", align: "right", render: (r) => html`<span class="num">${f.pct(r.share, 1)}</span>` },
    { label: "Last request", render: (r) => f.ago(r.last) }], rows }) });
}

function usageTab(a) {
  const x = timeAxis(96, 900);
  return html`<div class="grid grid-2">
    ${panel({ title: "Window usage", sub: "Percent used, by who", body: chart({ kind: "stacked", x, fmt: (v) => `${v.toFixed(0)}%`, series: [{ label: "Owner", color: "var(--quota-owner)", data: series(96, 0, 0.35, 0.4, 0, 0.6) }, { label: "Grants", color: "var(--quota-grant)", data: series(96, 0, 0.1, 0.15) }, { label: "Public", color: "var(--quota-public)", data: series(96, 0, 0.08, 0.12) }].map((s) => ({ ...s, data: s.data.map((v, i) => +(v * (i / 4)).toFixed(2)) })) }) })}
    ${panel({ title: "Requests by model", body: chart({ kind: "bars", x: x.filter((_, i) => i % 4 === 0), fmt: (v) => v.toFixed(0), series: [{ label: a.provider === "anthropic" ? "claude-sonnet-5-5" : "main model", data: series(24, 0, 20, 14, 0, 30) }, { label: "other", data: series(24, 0, 6, 6) }] }) })}
  </div>`;
}

function settingsTab(a) {
  return html`<div class="grid grid-2">
    ${panel({ title: "Account details", body: html`<div class="stack">${field({ id: "a-label", label: "Display name", control: input({ id: "a-label", value: a.label }) })}
      ${a.monthlyFee ? field({ id: "a-fee", label: "Monthly fee", hint: "Used to show how much value the subscription gives at list price.", control: input({ id: "a-fee", value: `$${a.monthlyFee}`, mono: true }) }) : ""}
      ${toggle({ id: "a-pause", label: "Pause sharing (only you can use it)", checked: false })}</div>`, foot: html`<div class="row" style="justify-content:flex-end">${button({ label: "Save", variant: "primary", action: "saved" })}</div>` })}
    ${panel({ title: "Sign-in", body: html`<div class="stack"><p class="muted" style="font-size:var(--text-sm)">Sign in again if the provider revoked access or you changed your password. The desktop app opens your browser and sends the new credential to the server.</p>
      <div>${button({ label: "Sign in again", icon: "login", action: "reauth" })}</div><hr class="divider">
      <p class="muted" style="font-size:var(--text-sm)">Disconnecting deletes the stored credential. Guests lose access at once; usage history stays.</p><div>${button({ label: "Disconnect account", icon: "unlink", variant: "danger", action: "disconnect" })}</div></div>` })}
  </div>`;
}

/* ---------------- connect wizard ---------------- */
const SUBS = ["anthropic", "openai-codex", "github-copilot", "gemini-cli", "antigravity", "kiro", "qwen", "kimi"];
const KEYED = ["openai", "deepseek", "openrouter", "zai"];
export function connect() {
  const step = +(state.ui.wizStep || 0);
  const prov = state.ui.wizProvider ? providers[state.ui.wizProvider] : null;
  const names = ["Provider", "Sign in", "Sharing", "Done"];
  const card = (id) => { const p = providers[id]; return html`<button class="radio-card" style="text-align:left;width:100%" data-action="wiz-provider" data-value="${id}" aria-pressed="${state.ui.wizProvider === id}">
    ${providerLogo(p)}<div><strong>${p.name}</strong><div class="muted" style="font-size:var(--text-sm)">${p.oauth ? "Sign in with your subscription" : "Paste an API key"}</div></div></button>`; };
  let body;
  if (step === 0) body = html`<div class="stack-lg"><div class="stack"><h3>Subscriptions</h3><div class="grid grid-4">${SUBS.map(card)}</div></div>
    <div class="stack"><h3>API keys</h3><div class="grid grid-4">${KEYED.map(card)}</div></div></div>`;
  else if (step === 1 && prov?.oauth) body = html`<div class="grid grid-2"><div class="stack">
      ${alert({ tone: "info", title: "Sign-in happens on this computer", body: `Your browser opens ${prov.name}'s own sign-in page. Your password never reaches KeyConnect; only the resulting token is sent to the server, encrypted.` })}
      <div class="stack" style="padding:var(--space-4);border:1px solid var(--border);border-radius:var(--radius-lg)">
        <div class="row">${icon("hourglass", "warn")}<strong>Waiting for you to finish in the browser</strong></div>
        <p class="muted" style="font-size:var(--text-sm)">If the browser did not open, use this code at the provider's device page:</p>
        ${copyable("QHX4-27PL")}<a href="#" class="row" style="display:inline-flex;font-size:var(--text-sm)">${icon("external-link", "icon-sm")} Open sign-in page again</a></div></div>
    ${panel({ title: "What KeyConnect stores", body: html`<ul class="stack" style="padding-left:var(--space-4);margin:0;font-size:var(--text-sm)"><li>Access and refresh token, encrypted at rest.</li><li>Your account email, to label usage.</li><li>Nothing from your conversations beyond token counts.</li></ul>` })}</div>`;
  else if (step === 1) body = html`<div class="stack" style="max-width:520px">${field({ id: "w-key", label: `${prov.name} API key`, hint: "Stored encrypted. Only its last 4 characters are ever shown.", control: input({ id: "w-key", type: "password", mono: true, placeholder: "sk-..." }) })}
    ${field({ id: "w-plan", label: "Billing", control: select({ id: "w-plan", options: [["metered", "Pay per token"], ["prepaid", "Prepaid balance"], ["unlimited", "Unlimited / flat rate"]] }) })}</div>`;
  else if (step === 2) body = html`<div class="stack" style="max-width:620px">
    ${alert({ tone: "ok", title: `Connected as ${prov?.oauth ? "ben.miller@northwind-labs.dev" : "key ending 9f2c"}`, body: "6 models are available on this account. Quota is read from the provider." })}
    <fieldset class="stack"><legend class="label">Who may use it</legend>
      <label class="radio-card"><input type="radio" name="w-share" checked><div><strong>Only me</strong><div class="muted" style="font-size:var(--text-sm)">You can share later from the account page.</div></div></label>
      <label class="radio-card"><input type="radio" name="w-share"><div><strong>Share ${prov?.oauth ? "20% of each window" : "$50 per week"} publicly</strong><div class="muted" style="font-size:var(--text-sm)">Team default set by your admin. You keep the rest.</div></div></label></fieldset>
    <p class="faint" style="font-size:var(--text-xs)">Sharing a personal subscription may break the provider's terms. KeyConnect keeps accounts private unless you choose otherwise.</p></div>`;
  else body = emptyState({ icon: "circle-check", title: "Account connected", body: "It is ready for requests now. The server refreshes the token automatically and tells you if it ever needs you to sign in again.", action: html`<div class="row">${button({ label: "Open account", variant: "primary", href: "#/accounts/a1" })}${button({ label: "Connect another", action: "wiz-restart" })}</div>` });
  return html`${pageHead({ title: "Connect account", desc: "Add a subscription or API key. Sign-in runs on this computer; the server only receives the resulting credential." })}
    ${steps(names, step)}${panel({ body: html`<div style="padding-top:var(--space-4)">${body}</div>`,
      foot: step < 3 ? html`<div class="row-between">${step > 0 ? button({ label: "Back", icon: "chevron-left", action: "wiz-back" }) : button({ label: "Cancel", href: "#/accounts" })}
        ${button({ label: step === 1 && prov?.oauth ? "I finished signing in" : step === 2 ? "Finish" : "Continue", variant: "primary", action: "wiz-next", disabled: step === 0 && !prov })}</div>` : "" })}`;
}

export const actions = {
  "acct-tab": (el) => { state.ui.acctTab = el.dataset.value; render(); },
  "acct-detail-tab": (el) => { const id = location.hash.split("/").pop(); state.ui[`acct-${id}`] = el.dataset.value; render(); },
  reauth: () => toast("Browser opened for sign-in", "Finish signing in there. This page updates by itself.", "external-link"),
  "share-public": (el) => { state.ui.shareDraft.public = +el.value; render(); document.getElementById("s-public")?.focus(); },
  "share-unit": (el) => { state.ui.shareDraft.mode = el.dataset.value; state.ui.shareDraft.public = el.dataset.value === "usd" ? 150 : 70e6; render(); },
  "share-reset": () => { state.ui.shareDraft = null; render(); },
  "share-save": () => { const d = state.ui.shareDraft; const a = accountById(d.id); a.share = { ...a.share, public: d.public, grants: d.grants, mode: d.mode }; toast("Sharing saved", "Applies to the next request.", "circle-check"); },
  "grant-remove": (el) => { state.ui.shareDraft.grants.splice(+el.dataset.i, 1); render(); },
  "grant-add": () => openOverlay(() => modal({ title: "Add grant", body: html`
    ${field({ id: "gr-who", label: "Group or person", hint: "Groups come from Keycloak.", control: select({ id: "gr-who", options: [...groups.map((g) => [`group:${g.id}`, `Group: ${g.name}`]), ...users.filter((u) => u.id !== me.id).map((u) => [`user:${u.id}`, u.name])] }) })}
    ${field({ id: "gr-pct", label: "Share of each window", control: html`<div class="input-group">${input({ id: "gr-pct", value: "10", type: "number" })}<span class="muted">%</span></div>` })}`,
    foot: html`${button({ label: "Cancel", action: "close-overlay" })}${button({ label: "Add grant", variant: "primary", action: "grant-added" })}` })),
  "grant-added": () => { const [type, subject] = document.getElementById("gr-who").value.split(":"); state.ui.shareDraft.grants.push({ type, subject, pct: +document.getElementById("gr-pct").value || 10 }); closeOverlay(); },
  disconnect: () => openOverlay(() => modal({ title: "Disconnect this account?", body: html`<p>The stored credential is deleted and guests lose access immediately. Usage history is kept for reports.</p>`,
    foot: html`${button({ label: "Keep account", action: "close-overlay" })}${button({ label: "Disconnect", variant: "danger", action: "close-overlay" })}` })),
  saved: () => toast("Saved"),
  "wiz-provider": (el) => { state.ui.wizProvider = el.dataset.value; render(); },
  "wiz-next": () => { state.ui.wizStep = Math.min(3, (+state.ui.wizStep || 0) + 1); render(); },
  "wiz-back": () => { state.ui.wizStep = Math.max(0, (+state.ui.wizStep || 0) - 1); render(); },
  "wiz-restart": () => { state.ui.wizStep = 0; state.ui.wizProvider = null; render(); },
};
