// Sign-in plus capacity helpers shared by metrics and account detail.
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
  ${panel({ body: html`<form class="stack" style="padding-top:var(--space-4)" onsubmit="localStorage.setItem('kc-signed-in','1');location.hash='#/';location.reload();return false">
    ${field({ id: "server", label: "Server address", hint: "The KeyConnect server your team runs.", control: input({ id: "server", value: "https://keys.northwind-labs.dev", type: "url" }) })}
    <button class="btn btn-primary" type="submit" style="height:40px">${icon("login")}<span>Sign in with Keycloak</span></button>
    <p class="muted" style="font-size:var(--text-sm)">Your browser opens the Northwind Labs sign-in page. You come back here automatically once you are signed in.</p>
  </form>` })}
  <p class="faint" style="font-size:var(--text-xs)">Desktop app 0.9.0 · server 0.9.0 (LiteLLM 1.111.0)</p></div></div>`;

export const actions = {};
