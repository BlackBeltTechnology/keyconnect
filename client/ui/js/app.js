// KeyConnect desktop app view, ported 1:1 from mockups/app/js/app.js (design D13, D15). The webview is the popover;
// tray menu and system notifications are native (Rust). Data comes from `/api/app/*` through bridge.js; the mockup's
// fixtures, mockup bar, simulated tray menu and notifications are gone.
import { html, toString, cls } from "./html.js";
import { on, call, api } from "./bridge.js";
import { markLetters, markOf } from "./provider-mark.js";

const mqLight = matchMedia("(prefers-color-scheme: light)"), mqMore = matchMedia("(prefers-contrast: more)");
const resolveTheme = (pref) => (pref === "system" ? (mqMore.matches ? "contrast" : mqLight.matches ? "light" : "dark") : pref);

const NO_ROOM = "Not enough room left to give";
const FIVE_ASKS = "You have 5 open asks. Wait for an answer first.";
const state = {
  status: null, screen: "accounts", step: 0, signin: "idle", setupError: "", open: {}, sheet: null, toast: null, draft: {}, rename: null,
  me: null, accounts: [], gifts: { received: [], given: [] }, queue: [], spare: [], low: null, askable: [], asks: { incoming: [], outgoing: [] },
  spareMovable: false, queueNote: "", saved: {}, fail: {},
  providers: [], theme: localStorage.getItem("kc-app-theme-pref") || "system",
  prefs: { asks: true, answers: true, login_expiry: true, gift_almost_gone: false, running_low: true },
};

/* ---------- helpers ---------- */
const icon = (n) => html`<svg class="icon" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const btn = ({ label, ic, kind = "", action, arg = "", title, disabled }) =>
  html`<button type="button" class="${cls("btn", kind, !label && "icon-only")}" data-action="${action}" data-arg="${arg}" ${title ? html`title="${title}" aria-label="${title}"` : ""} ${disabled ? "disabled" : ""}>${ic ? icon(ic) : ""}${label || ""}</button>`;
const first = (name) => String(name || "").split(" ")[0];
const initials = (name) => String(name || "").split(" ").map((p) => p[0]).join("").slice(0, 2);
// A provider's one-colour logo (vendor/providers.svg, LobeHub, MIT), or its first two letters.
const logoOf = (name, id) => { const m = markOf(id, name); return html`<span class="logo" aria-hidden="true">${m ? html`<svg><use href="#p-${m}"/></svg>` : markLetters(name)}</span>`; };
const group = () => state.me?.group?.name || "your group";
const num = (v) => (v === null || v === undefined || v === "" ? null : Number(v));
const floor5 = (v) => Math.floor((v + 1e-9) / 5) * 5;
const amt = (amount, unit) => (unit === "usd" ? `$${num(amount)}` : `${num(amount)}%`);
const every = (window) => (!window ? "every reset" : String(window).startsWith("every ") ? window : `every ${window}`);
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
// keep-server-on-sign-in / desktop-remember-servers: signed out after the wizard was finished once -> "Sign in to
// KeyConnect" with the remembered accounts, else the last used server.
const signInAgain = (s = state.status || {}) => !!(s.onboarded && (s.server || s.accounts?.length) && !s.signed_in && !s.pending_link);
// An account row (desktop-client "Account list in Settings"): the person, the server as small text; `check` marks the
// active one, an ended sign-in shows "Sign in". Rows that switch are buttons.
const rowBody = (a, check) => html`<span class="avatar" aria-hidden="true">${a.name ? initials(a.name) : icon("user")}</span><span class="grow"><span class="title u-block">${a.name || "Your account"}</span><span class="sub">${a.host}</span></span>
  ${a.ended ? html`<span class="badge warn">${icon("alert-circle")}Sign in</span>` : check && a.active ? icon("check") : ""}`;
function accountRow(a, { check = true, tap = true, action = "switch" } = {}) {
  if (!tap || (check && a.active)) return html`<div class="row acct" ${a.active && check ? html`aria-current="true"` : ""}>${rowBody(a, check)}</div>`;
  return html`<button type="button" class="row row-btn acct" data-action="${action}" data-arg="${a.id}">${rowBody(a, check)}</button>`;
}
const addRow = () => html`<button type="button" class="row row-btn bordered" data-action="add-account"><span class="grow"><span class="title u-block">Add account</span></span>${icon("plus")}</button>`;
// "Other server" (desktop-client "Other server"): the host as small text until the field is asked for.
function serverChoice(f, id) {
  const host = state.status?.host || "";
  if (!f.other) return html`<p class="sub server-line">${host} ${btn({ label: "Other server", kind: "ghost sm", action: "other-server" })}</p>`;
  return html`<label class="field"><span class="label">Server</span>
    <span class="input-wrap"><input class="input" id="${id}" value="${f.value}" aria-label="Server" autocomplete="url" data-bind="${id}">
      ${btn({ ic: "x", kind: "ghost sm clear", action: "clear-server", title: "Clear server" })}</span></label>`;
}
// One team (home group) for sharing; "many" without a home team or "none": nothing to share (identity).
// Signed in: the shell says so, or the app screens are shown (tests set only `setup`).
const signedIn = () => !!state.status?.signed_in || !state.status?.setup;
const inTeam = () => !["many", "none"].includes(state.me?.group_state);
// Askable accounts, most room first, the ones that cannot be asked last (desktop-client "Big teams show the top three").
// desktop-client "Ask someone for tokens": the caller's latest ask first (newest first), then never-asked accounts by most
// room left (askable first among them).
const askedAt = (x) => (x.last_asked_at ? Date.parse(x.last_asked_at) : -Infinity);
const byAsk = (list) => [...list].sort((a, b) => askedAt(b) - askedAt(a) || Number(b.can_ask) - Number(a.can_ask) || (num(b.left_pct) ?? -1) - (num(a.left_pct) ?? -1));
const TOP = 3;
// desktop-client "Settings save as you change them": a quiet "Saved" next to the control for 2 s, or the reason a save failed.
// Painted into its `data-mark` slot without a re-render, so a field being typed in keeps its focus.
const MARK_MS = 2000;
const mark = (key) => {
  const f = state.fail[key];
  return html`<span class="mark" data-mark="${key}">${f ? html`<span class="hint error" role="alert">${f}</span>`
    : state.saved[key] ? html`<span class="hint saved" role="status" data-testid="saved-${key}">${icon("check")}Saved</span>` : ""}</span>`;
};
const paintMark = (key) => document.querySelectorAll(`[data-mark="${key}"]`).forEach((n) => { n.outerHTML = toString(mark(key)); });
const marks = {};
function flash(key, error) {
  delete state.fail[key]; delete state.saved[key]; clearTimeout(marks[key]);
  if (error) state.fail[key] = error;
  else { state.saved[key] = true; marks[key] = setTimeout(() => { delete state.saved[key]; paintMark(key); }, MARK_MS); }
  paintMark(key);
}
const saveErr = (e) => (!e?.status ? "Couldn't save. Check your connection." : e.message || "Couldn't save. Try again.");
const shareable = (a) => !["rate_limited", "unlimited"].includes(a.plan);
const giftSum = (a) => (a.gifts_given || []).reduce((s, g) => s + (num(g.amount) || 0), 0);
const usageUnknown = (a) => a.sharing_enabled && (a.windows || []).some((w) => !w.known);
// Right-hand quota figure; before the first reading (no request yet, account not shared) say so in words.
function freeLine(pct, label, stale = false) {
  return pct == null
    ? html`<span class="free"><span class="sub">Not measured yet</span></span>`
    : html`<span class="free${stale ? " stale" : ""}"><b>${Math.round(pct)}%</b><span class="sub">${label}</span></span>`;
}

function inTime(iso) {
  if (!iso) return "";
  const m = Math.max(0, Math.round((new Date(iso) - Date.now()) / 60000));
  if (m < 60) return `${m} min`;
  if (m < 24 * 60) return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
  const d = Math.round(m / 1440);
  return `${d} ${d === 1 ? "day" : "days"}`;
}
function ago(iso) {
  const m = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  if (m < 1) return "Just now";
  if (m < 60) return `${m} min ago`;
  if (m < 1440) return `${Math.floor(m / 60)} h ago`;
  const d = Math.floor(m / 1440);
  return d === 1 ? "Yesterday" : `${d} days ago`;
}
const DUR = { "1d": "1 day", "1w": "1 week", until_stopped: "Until stopped" };
const sharingLine = (a) => {
  if (!a.sharing_enabled && !(a.gifts_given || []).length) return "Only you";
  return [a.sharing_enabled ? `Group ${a.limit_pct}%` : "", ...(a.gifts_given || []).map((g) => `${first(g.receiver.name)} ${amt(g.amount, g.unit)}`)]
    .filter(Boolean).join(" · ");
};
const limitBounds = (a) => ({ min: a.limit_min_pct ?? Math.max(10, Math.ceil((giftSum(a) - 1e-9) / 5) * 5), max: a.limit_max_pct ?? 80 });
const say = (v, spare) => `Others can use your tokens until ${v}% are used. You are never stopped.${spare ? " Near the reset, others may also use what you likely won't." : ""}`;
const openAsks = () => state.asks.outgoing.filter((o) => o.status === "open");
// Names (subscription-accounts "Account names"): the name is the title; the provider (plan, the owner's email) under it.
const meta = (a) => [a.provider_name, a.plan_name, a.provider_email].filter(Boolean).join(" · ");
// In sentences for others, like the server: "Claude 2" as is, a chosen name with its provider ("'Work' (Claude)").
const named = (label, provider) => {
  const l = String(label || "").toLowerCase(); const p = String(provider || "").toLowerCase();
  return !p || l === p || l.startsWith(`${p} `) ? label : `'${label}' (${provider})`;
};
// "until Fri" within a week, else "until Dec 3".
const untilDay = (iso) => {
  const d = new Date(iso);
  return d - Date.now() < 6 * 86400e3 ? d.toLocaleDateString("en-US", { weekday: "short" }) : d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
};
const DOLLAR_PLANS = ["metered", "prepaid"];
const feeHint = (a) => (a.fee_by_owner ? "Set by you. Clear it to use the plan's price."
  : a.plan_name && a.fee_usd != null ? `From your ${a.plan_name} plan. Enter what you pay if it differs.`
    : "Enter what you pay to compare value in Metrics.");
// Default name of the next account of a provider, like the server ("Claude", "Claude 2").
const nextName = (p) => {
  const have = new Set(state.accounts.map((a) => a.label.toLowerCase()));
  if (!have.has(p.name.toLowerCase())) return p.name;
  let n = 2; while (have.has(`${p.name} ${n}`.toLowerCase())) n += 1;
  return `${p.name} ${n}`;
};

/** Usage of a window: split by who used it when the server sends it, else one bar; dynamic widths set after render. */
const split = (a, w) => {
  if (!w) return "";
  const used = Math.round(w.used_pct ?? 0);
  const items = w.owner_pct !== undefined
    ? [["owner", "You", w.owner_pct], ["grant", "Your gifts", w.gifts_pct], ["public", "Group", w.group_pct]].filter((i) => i[2] > 0)
    : [["owner", "Used", used]].filter((i) => i[2] > 0);
  const stop = a.sharing_enabled || (a.gifts_given || []).length ? a.limit_pct : null;
  return html`<div class="bar" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${used}" aria-label="${a.label}: ${used}% of this ${w.window} window used${stop ? `, others stop at ${stop}%` : ""}">
      ${items.map(([k, , p]) => html`<i class="${k}" data-w="${p}"></i>`)}${stop ? html`<span class="stop" data-l="${stop}" title="Others stop here"></span>` : ""}</div>
    ${items.length ? html`<div class="key">${items.map(([k, l, p]) => html`<span><i class="${k}"></i>${l} <b>${Math.round(p)}%</b></span>`)}${stop ? html`<span><i class="stop-key"></i>Others stop at <b>${stop}%</b></span>` : ""}</div>` : ""}`;
};
const giftStyle = (used, gift) => (used * 100 >= 90 * gift - 1e-9 ? "danger" : used * 100 >= 75 * gift - 1e-9 ? "warn" : "mine");
const myBar = (g) => {
  const gift = num(g.amount) || 1; const used = g.used_pct ?? 0;
  return html`<div class="bar" role="meter" aria-valuemin="0" aria-valuemax="${gift}" aria-valuenow="${used}" aria-label="Your tokens from ${g.account_label}">
    <i class="${giftStyle(used, gift)}" data-w="${Math.min(100, (used / gift) * 100)}"></i></div>`;
};

/* ---------- screens ---------- */
const STEPS = ["Server", "Sign in"];
const PREFS = [["asks", "Someone asks you for tokens", "Say yes or no right in the notification"], ["answers", "Someone answers your ask"], ["login_expiry", "A login is about to expire", "One click to sign in again"], ["gift_almost_gone", "Tokens someone gives you are almost gone"], ["running_low", "Running low", "When 15% or less is left"]];
const sw = (k, label, sub) => html`<label class="row u-py2"><span class="grow"><span class="u-block">${label}</span>${sub ? html`<span class="sub">${sub}</span>` : ""}</span><input type="checkbox" class="switch" ${state.prefs[k] ? "checked" : ""} data-action="pref-save" data-arg="${k}"></label>`;
// First start with an address in the installer's name (easy-first-sign-in): the server in plain sight, one click. Nothing
// is contacted before it. "Other server" sets `state.addr`: the Server step, with Back.
const suggested = (s = state.status || {}) => (s.suggested && !s.server && !s.pending_link ? s.suggested : null);
const FINISH = html`<h1>Finish in your browser</h1><div class="spinner" role="status" aria-label="Waiting"></div>`;
const COMPANY = "Your company sign-in (Keycloak) opened in the browser.";
const serverCard = (server) => html`<div class="card"><div class="row"><span class="logo" aria-hidden="true">${icon("server")}</span><p class="grow u-host">${new URL(server).host}</p></div></div>`;
function firstScreen(server) {
  if (state.signin === "waiting") {
    return html`<div class="setup"><div class="setup-body">${FINISH}<p class="muted">${COMPANY}</p></div>
      <div class="actions"><span></span>${btn({ label: "Cancel", kind: "ghost", action: "signin-cancel" })}</div></div>`;
  }
  return html`<div class="setup"><div class="setup-body"><h1>Sign in to KeyConnect</h1>
    ${serverCard(server)}
    <p class="muted">Opens in your browser.</p>${state.setupError ? html`<p class="hint error" role="alert">${state.setupError}</p>` : ""}${notices()}</div>
    <div class="actions">${btn({ label: "Other server", kind: "ghost", action: "other-first" })}${btn({ label: "Sign in", ic: "login", kind: "primary", action: "signin-first" })}</div></div>`;
}
function againScreen() {
  const s = state.status || {}; const waiting = state.signin === "waiting";
  const err = state.setupError ? html`<p class="hint error" role="alert">${state.setupError}</p>` : "";
  const ended = state.signinAccount && (s.accounts || []).find((a) => a.id === state.signinAccount);
  if (waiting) {
    return html`<div class="setup"><div class="setup-body">${FINISH}
      <p class="muted">${ended ? `${ended.name || "Your account"} · ${ended.host}` : COMPANY}</p></div>
      <div class="actions">${ended ? btn({ label: "Remove account", ic: "trash", kind: "ghost danger-text", action: "remove-account", arg: ended.id }) : html`<span></span>`}${btn({ label: "Cancel", kind: "ghost", action: "signin-cancel" })}</div></div>`;
  }
  const accounts = s.accounts || [];
  if (accounts.length && !state.other) {
    return html`<div class="setup"><div class="setup-body"><h1>Sign in to KeyConnect</h1>
      <div class="card">${accounts.map((a) => accountRow(a, { check: false }))}${addRow()}</div>${err}${notices()}</div></div>`;
  }
  const f = state.other || { other: false, value: s.server || "" };
  const empty = f.other && !f.value.trim();
  return html`<div class="setup"><div class="setup-body"><h1>Sign in to KeyConnect</h1>${serverChoice(f, "signin-addr")}${err}${notices()}</div>
    <div class="actions">${f.other ? btn({ label: "Back", kind: "ghost", action: "other-back" }) : html`<span></span>`}${btn({ label: "Sign in", ic: "login", kind: "primary", action: "signin", disabled: empty })}</div></div>`;
}
// Add account (desktop-client "Add account"): the active server as small text; "Other server" reveals the field.
function addScreen() {
  const f = state.add; const empty = f.other && !f.value.trim();
  const err = state.setupError ? html`<p class="hint error" role="alert">${state.setupError}</p>` : "";
  return html`<div class="setup"><div class="setup-body"><h1>Add account</h1>${serverChoice(f, "add-addr")}${err}</div>
    <div class="actions">${btn({ label: "Back", kind: "ghost", action: "add-back" })}${btn({ label: "Sign in", ic: "login", kind: "primary", action: "add-go", disabled: empty })}</div></div>`;
}
// "Switch to <host>?" for an "Open in app" link while signed in (desktop-client "Switching to another server"), or "You're
// signed in as Nora here" when the website that sent it is open for somebody else (`kind: "person"`).
function linkScreen(link) {
  const accounts = link.accounts || [];
  const several = accounts.length > 1;
  const person = link.kind === "person"; const theirs = accounts[0]?.name;
  const no = person && link.name ? `Stay as ${first(link.name)}` : "No";
  const yes = !person ? "Switch" : !accounts.length ? "Add account" : theirs ? `Switch to ${first(theirs)}` : "Switch";
  return html`<div class="setup"><div class="setup-body"><h1>${link.text}</h1>${person ? html`<p class="muted">The website is open for ${theirs || "someone else"}.</p>` : ""}
    ${accounts.length ? html`<div class="card">${accounts.map((a) => accountRow(a, { check: false, tap: several, action: "link-pick" }))}</div>` : ""}</div>
    <div class="actions">${btn({ label: no, kind: "ghost", action: "link", arg: "no" })}${several ? "" : btn({ label: yes, kind: "primary", action: "link", arg: "yes" })}</div></div>`;
}
// "KeyConnect on this computer" (A1): probed once on the first-run Server step.
function localCard(link) {
  if (link || state.status?.server) return "";
  if (state.local === undefined) {
    state.local = null;
    call("local_server").then((o) => { state.local = o || null; if (o) render(); }).catch(() => {});
  }
  return state.local ? html`<div class="card found"><div class="row"><span class="logo" aria-hidden="true">${icon("device-desktop")}</span>
    <span class="grow"><span class="title u-block">KeyConnect on this computer</span><span class="sub">${new URL(state.local).hostname} · certificate trusted</span></span>
    ${btn({ label: "Use it", kind: "sm", action: "use-local" })}</div></div>` : "";
}
function setup() {
  const link = state.status?.pending_link;
  if (link && link.kind !== "confirm") return linkScreen(link);
  if (state.add) return addScreen();
  if (signInAgain()) return againScreen();
  const offer = suggested();
  if (offer && state.addr === undefined) return firstScreen(offer);
  const st = state.step; const waiting = state.signin === "waiting";
  const err = state.setupError ? html`<p class="hint error" role="alert">${state.setupError}</p>` : "";
  const body = [
    () => link ? html`<h1>${link.text}</h1><p class="muted">KeyConnect connects only after you confirm.</p>
        <div class="actions">${btn({ label: "No", kind: "ghost", action: "link", arg: "no" })}${btn({ label: "Connect", kind: "primary", action: "link", arg: "yes" })}</div>`
      : html`<h1>Connect to your server</h1>${localCard(link)}${state.local
        ? html`<p class="muted">Or on your team's KeyConnect website open <b>Desktop app</b> and click <b>Open in app</b>.</p>`
        : html`<p class="muted">Easiest: on your team's KeyConnect website open <b>Desktop app</b> and click <b>Open in app</b>.</p>`}
      <label class="field"><span class="label">${state.local ? "Server address" : "Or enter the server address"}</span><input class="input" id="server-addr" placeholder="https://keyconnect.your-company.tld" aria-label="Server address" autocomplete="url" value="${state.addr ?? state.status?.server ?? ""}" data-bind="addr"></label>${err}`,
    () => waiting ? html`${FINISH}<p class="muted">${COMPANY}</p>`
      : html`<h1>Sign in</h1>${state.status?.server ? serverCard(state.status.server) : ""}<p class="muted">Opens in your browser.</p>${err}${notices()}`,
  ][st]();
  const next = st === 0 && link ? null : st === 1 ? (waiting ? null : btn({ label: "Sign in", ic: "login", kind: "primary", action: "signin" })) : btn({ label: "Continue", kind: "primary", action: "step", arg: 1 });
  return html`<div class="setup">
    <ol class="steps" aria-label="Setup steps">${STEPS.map((x, i) => html`<li class="${i < st ? "done" : i === st ? "now" : ""}" ${i === st ? html`aria-current="step"` : ""}><span>${i < st ? icon("check") : i + 1}</span>${x}</li>`)}</ol>
    <div class="setup-body">${body}</div>
    <div class="actions">${st > 0 && !waiting ? btn({ label: "Back", kind: "ghost", action: "step", arg: st - 1 }) : waiting ? btn({ label: "Cancel", kind: "ghost", action: "signin-cancel" }) : offer ? btn({ label: "Back", kind: "ghost", action: "first-back" }) : html`<span></span>`}${next || ""}</div>
  </div>`;
}

function head(title, back) {
  return html`<div class="app-head">
    ${back ? btn({ ic: "chevron-left", kind: "ghost", action: "go", arg: back, title: "Back" }) : html`<span class="brand-mark" aria-hidden="true">${icon("key")}</span>`}
    <h1>${title}</h1>
    ${back ? "" : btn({ ic: "settings", kind: "ghost", action: "go", arg: "settings", title: "Settings" })}
  </div>`;
}

function tabs() {
  const n = state.asks.incoming.filter((r) => r.status === "open").length;
  return html`<div class="tabs" role="tablist" aria-label="Sections">
    <button class="tab" role="tab" aria-selected="${state.screen === "accounts"}" data-action="go" data-arg="accounts">Accounts</button>
    <button class="tab" role="tab" aria-selected="${state.screen === "requests"}" data-action="go" data-arg="requests">Asks${n ? html`<span class="count" aria-label="${n} waiting">${n}</span>` : ""}</button>
  </div>`;
}

const WINDOW_NAME = { "5h": "5-hour", "1d": "Daily", "7d": "Weekly", week: "Weekly", "1mo": "Monthly" };
/** One quota window of an own account: its name and next reset, then its bar. Unknown usage keeps the card's shape with an
 *  empty track and no percentage; "Usage unknown" is said once, in the header when it already says so, else on the window. */
const windowRow = (a, w, i) => {
  const name = WINDOW_NAME[w.window] || w.window; const gap = i ? "u-mt1" : "u-mt2px";
  const v = lastOf(w);
  if (v == null) return html`<p class="hint ${gap}">${name}${usageUnknown(a) ? "" : " · Usage unknown"}</p><div class="bar bar-unknown" aria-hidden="true"></div>`;
  const at = w.reset_at ? Date.parse(w.reset_at) : NaN;
  const reset = at > Date.now() ? ` · New tokens in ${inTime(w.reset_at)}` : at ? " · New tokens arrived" : "";
  return html`<p class="hint ${gap}">${name}${reset}</p>${split(a, { ...w, used_pct: v })}`;
};
// Last known usage (9.11): a signed-out row, or a window whose snapshot is stale, keeps the stored value, dimmed, with
// "Last known <time> ago"; the app never drops usage it once had.
const lastOf = (w) => w.used_pct ?? w.last_used_pct ?? null;
const staleUsage = (a) => a.status === "needs_login" || (a.windows || []).some((w) => w.used_pct == null && w.last_used_pct != null);
function lastKnown(a) {
  const seen = (a.windows || []).filter((w) => a.status === "needs_login" || w.used_pct == null).map((w) => w.observed_at).filter(Boolean).sort();
  return seen.length ? html`<p class="hint u-mt2px" data-testid="last-known-${a.id}">Last known ${ago(seen[0]).toLowerCase()}</p>` : "";
}
function leftOf(a) {
  if (!staleUsage(a)) return a.left_pct;
  const v = (a.windows || []).map(lastOf).filter((x) => x != null);
  return v.length ? 100 - Math.max(...v) : null;
}

function ownRow(a) {
  const open = state.open[a.id]; const b = limitBounds(a);
  const d = state.draft[a.id] || (state.draft[a.id] = { open: a.sharing_enabled, limit: a.limit_pct ?? b.max, spare: a.leftovers_enabled, fee: a.fee_by_owner ? a.fee_usd ?? "" : "" });
  const gives = a.gifts_given || [];
  const out = a.status === "needs_login"; // desktop-client "Sign in again from the account row" (9.11)
  const stale = staleUsage(a); const left = leftOf(a);
  const sub = out ? ""
    : a.paused_by === "admin" ? html`<span class="badge danger">${icon("alert-triangle")}Paused by an admin</span>`
    : usageUnknown(a) ? html`<span class="sub">Usage unknown, shared use paused</span>` : html`<span class="sub">${sharingLine(a)}</span>`;
  const logo = logoOf(a.provider_name || a.label, a.provider);
  const r = state.rename?.id === a.id ? state.rename : null;
  const top = r ? html`<div class="row">${logo}<span class="grow">
      <input class="input rename" id="rename-${a.id}" aria-label="Account name" maxlength="40" autocomplete="off" spellcheck="false" value="${r.value}" data-bind="rename">
      ${r.error ? html`<p class="hint error" role="alert">${r.error}</p>` : ""}</span></div>`
    : html`<div class="row-head"><button class="row row-btn" data-action="toggle" data-arg="${a.id}" aria-expanded="${!!open}">
      ${logo}<span class="grow"><span class="title u-block">${a.label}</span><span class="sub u-block">${meta(a)}</span>${sub}</span>
      ${left == null && (a.windows || []).length ? "" : freeLine(left, "left", stale)}
    </button>${mark(`name-${a.id}`)}${btn({ ic: "pencil", kind: "ghost sm", action: "rename", arg: a.id, title: `Rename ${a.label}` })}</div>`;
  const fee = DOLLAR_PLANS.includes(a.plan) ? "" : html`<div class="field"><label class="label" for="fee-${a.id}">Plan fee per month (optional)</label>
      <input class="input" id="fee-${a.id}" inputmode="decimal" autocomplete="off" placeholder="${a.fee_by_owner ? "" : a.fee_usd ?? ""}" value="${d.fee}" data-bind="fee" data-arg="${a.id}" aria-describedby="fee-h-${a.id}">
      <p class="hint" id="fee-h-${a.id}">${feeHint(a)}</p>${mark(`fee-${a.id}`)}</div>`;
  return html`<div class="card">
    ${top}
    ${out ? html`<div class="relogin"><span class="badge danger">${icon("alert-triangle")}Signed out</span>${btn({ label: "Sign in again", ic: "login", kind: "primary sm", action: "relogin", arg: a.id })}</div>` : ""}
    <div class="u-pad-bar${stale ? " stale" : ""}">${stale ? lastKnown(a) : ""}${(a.windows || []).map((x, i) => windowRow(a, x, stale ? i + 1 : i))}</div>
    ${open ? html`<div class="expand">
      <label class="kv u-center"><span class="u-text">Let my group use it</span><input type="checkbox" class="switch" ${d.open ? "checked" : ""} data-bind="open" data-arg="${a.id}"></label>${mark(`open-${a.id}`)}
      ${out ? html`<p class="hint">Others can't use it until you sign in again. Your settings and gifts stay as they are.</p>` : ""}
      ${!shareable(a) ? "" : d.open || gives.length ? html`<div class="field">
        <div class="kv"><label for="lim-${a.id}">Don't let others go over</label><span class="mid-pct" data-out="lim-${a.id}">${d.limit}%</span></div>
        <input type="range" id="lim-${a.id}" min="${b.min}" max="${b.max}" step="5" value="${d.limit}" data-bind="limit" data-arg="${a.id}">
        <p class="say" data-out="say-${a.id}">${say(d.limit, d.spare)}</p>${mark(`limit-${a.id}`)}</div>
      <label class="kv u-start u-gap3"><span><span class="u-text u-block">Give away what I won't use</span><span class="hint">Just before new tokens arrive, others can use what's left over. You couldn't use it anyway.</span></span><input type="checkbox" class="switch" ${d.spare ? "checked" : ""} data-bind="spare" data-arg="${a.id}"></label>${mark(`spare-${a.id}`)}` : html`<p class="hint">Only you can use it. Turn this on to let people in ${group()} use some of your tokens.</p>`}
      ${shareable(a) && gives.length ? html`<div class="field"><span class="label">You give</span>
        ${gives.map((g) => html`<div class="kv u-center"><span class="u-text">${g.receiver.name} · ${amt(g.amount, g.unit)} ${every(g.window_label)}</span>${btn({ label: "Stop", kind: "ghost sm", action: "revoke", arg: `${a.id}:${g.gift_id}` })}</div>`)}</div>` : ""}
      ${fee}
      <div class="actions">${btn({ label: "Disconnect", kind: "ghost sm danger-text", action: "disconnect", arg: a.id })}</div>
    </div>` : ""}
  </div>`;
}

function sharedRow(g) {
  const askable = state.askable.find((x) => x.account_id === g.account_id);
  return html`<div class="card"><div class="row u-pb0">
      ${logoOf(g.provider_name || g.account_label)}
      <span class="grow"><span class="title u-block">${g.account_label}</span><span class="sub">${g.provider_name ? `${g.provider_name} · ` : ""}${first(g.giver.name)} gives you ${amt(g.amount, g.unit)} ${every(g.window_label)}</span></span>
      ${freeLine(g.left_pct, "left for you")}</div>
    <div class="u-pad-bar">${myBar(g)}
      <div class="kv u-xs u-center"><span>You used ${amt(g.used_pct ?? 0, g.unit)}${g.reset_at ? ` · new tokens in ${inTime(g.reset_at)}` : ""}</span>${askable ? btn({ label: "Ask for more", kind: "ghost sm", action: "request", arg: g.account_id }) : ""}</div></div>
  </div>`;
}

function askRow(x) {
  const pend = state.asks.outgoing.find((o) => o.account_id === x.account_id && o.status === "open");
  const who = first(x.owner.name); const full = openAsks().length >= 5;
  const badge = pend ? html`<span class="badge accent">${icon("hourglass")}Asked for ${amt(pend.amount, pend.unit)}</span>`
    : !x.can_ask ? html`<span class="badge">${x.reason === "Needs sign-in" ? "Signed out" : x.reason}</span>` : "";
  return html`<div class="card"><div class="row">
    ${logoOf(x.provider_name || x.label)}
    <span class="grow"><span class="title u-block">${x.label}</span><span class="sub">${x.ask_only ? `${who} · ${x.group_name}` : who}</span></span>
    ${badge || btn({ label: "Ask", kind: "sm", action: "request", arg: x.account_id, title: `Ask ${who}`, disabled: full })}
  </div></div>`;
}

// The spare tokens' accounts (desktop-client "Spare tokens contents in the queue"): top 3, then "<N> more".
function poolList() {
  const row = (x) => html`<li class="${x.needs_sign_in ? "off" : ""}">${logoOf(x.provider_name || x.label)}<span class="grow"><span class="title u-block">${x.label}</span><span class="sub">${first(x.owner.name)}</span></span>
    ${x.needs_sign_in ? html`<span class="badge">Signed out</span>` : x.left_pct == null ? html`<span class="free"><span class="sub">Usage unknown</span></span>` : html`<span class="free"><b>${Math.round(x.left_pct)}%</b><span class="sub">for ${group()}</span></span>`}</li>`;
  const more = state.spare.length - TOP;
  return html`<ul class="pool" aria-label="In the group's spare tokens">${state.spare.slice(0, TOP).map(row)}${more > 0 ? html`<li class="more">${btn({ label: `${more} more`, kind: "ghost sm", action: "spare-all" })}</li>` : ""}</ul>`;
}
// desktop-client "Your queue": every item in the stored order; "Group's spare tokens" moves like the others when the
// group allows it (`spare_movable`), else it stays last with no move buttons. Every move is saved at once.
const queueShown = () => (state.spareMovable ? state.queue : [...state.queue.filter((q) => q.kind !== "spare"), ...state.queue.filter((q) => q.kind === "spare")]);
function chainCard() {
  const items = queueShown(); const n = items.length;
  const moves = (i, name) => html`${btn({ ic: "chevron-up", kind: "ghost sm", action: "chain-up", arg: i, title: `Move ${name} up`, disabled: i === 0 })}${btn({ ic: "chevron-down", kind: "ghost sm", action: "chain-down", arg: i, title: `Move ${name} down`, disabled: i === n - 1 })}`;
  const k = state.spare.length; const opened = !!state.open.spare || (n === 1 && k > 0);
  const row = (q, i) => {
    if (q.kind === "spare") {
      return html`<li class="spare${i === n - 1 ? " last" : ""}${opened ? " open" : ""}"><span class="n">${i + 1}</span><span class="logo" aria-hidden="true">${icon("users")}</span><button type="button" class="grow row-btn u-p0" data-action="toggle-spare" aria-expanded="${opened}"><span class="title u-block">Group's spare tokens</span><span class="sub">${k} ${k === 1 ? "account" : "accounts"}</span></button>${k ? icon(opened ? "chevron-up" : "chevron-down") : ""}
        ${state.spareMovable ? moves(i, "Group's spare tokens") : ""}</li>`;
    }
    const own = q.kind === "own"; const a = own ? state.accounts.find((x) => x.id === q.account_id) : null;
    const g = own ? null : state.gifts.received.find((x) => x.gift_id === q.gift_id);
    const name = own ? a?.label : g?.account_label; const provider = own ? a?.provider_name : g?.provider_name;
    const sub = own ? "Your account" : g ? `Gift from ${first(g.giver.name)}${g.ends_at ? ` · until ${untilDay(g.ends_at)}` : ""}` : "";
    const fixed = !state.spareMovable; // the spare tokens stay last: the item before them cannot move down
    return html`<li class="${q.new ? "fresh" : ""}"><span class="n">${i + 1}</span>${logoOf(provider || name)}<span class="grow"><span class="title u-block">${name}${q.new ? html` <span class="badge accent">New</span>` : ""}</span><span class="sub">${sub}</span></span>
      ${btn({ ic: "chevron-up", kind: "ghost sm", action: "chain-up", arg: i, title: `Move ${name} up`, disabled: i === 0 })}${btn({ ic: "chevron-down", kind: "ghost sm", action: "chain-down", arg: i, title: `Move ${name} down`, disabled: i >= n - (fixed ? 2 : 1) })}</li>`;
  };
  return html`<div class="section"><div class="section-head"><h2>Your queue</h2></div>
    <div class="card chain" title="When one runs out, KeyConnect moves to the next. New gifts join the end; ended gifts leave by themselves.">
      <ol aria-label="Your queue">${items.map(row)}</ol>
      ${state.queueNote ? html`<p class="hint u-pad-row" role="status">${state.queueNote}</p>` : ""}
      ${opened && k ? poolList() : ""}</div></div>`;
}

function notices() {
  const s = state.status || {};
  const list = [...(s.must_update ? ["KeyConnect must be updated before it can talk to your server. The update installs by itself, or download it from the Desktop app page."] : []), ...(s.notices || [])];
  return list.map((n) => html`<div class="card notice" role="status">${icon("alert-triangle")}<span class="grow">${n}</span>${s.must_update && list[0] === n ? "" : btn({ ic: "x", kind: "ghost sm", action: "dismiss", arg: n, title: "Dismiss" })}</div>`);
}

// Running low (desktop-client "Running low banner"): dismissed until that window resets (kept per window + reset).
const lowKey = (l) => `${l.window}:${l.reset_ms}`;
function lowBanner() {
  const l = state.low;
  if (!l || l.kind !== "low" || localStorage.getItem("kc-low-dismissed") === lowKey(l)) return "";
  return html`<div class="card notice low" role="status">${icon("alert-triangle")}<span class="grow"><b>${l.left_pct}% left this ${l.window_label}</b></span>
    ${btn({ label: "Ask", kind: "primary sm", action: "ask-pick" })}${btn({ ic: "x", kind: "ghost sm", action: "dismiss-low", title: "Dismiss" })}</div>`;
}
const startButtons = () => html`<div class="stack">${btn({ label: "Ask for tokens", ic: "plus", kind: "primary", action: "ask-pick" })}${btn({ label: "Connect account", ic: "plug", action: "connect" })}</div>`;
function noTeam() {
  const many = state.me?.group_state === "many";
  return html`<div class="empty">${icon("users")}<p><b>${many ? "You're in more than one team" : "You're not in a team"}</b></p><p>Sharing is off until your admin sets one team as home.</p></div>`;
}
function accountsScreen() {
  if (!inTeam()) return html`${notices()}${noTeam()}`;
  if (!state.accounts.length && !state.gifts.received.length) {
    if (!state.spare.length) return html`${notices()}<div class="empty">${icon("plug")}<p>No accounts yet.</p>${startButtons()}</div>`;
    return html`${notices()}${lowBanner()}${chainCard()}<div class="empty u-p3">${startButtons()}</div>`;
  }
  return html`${notices()}${lowBanner()}
    <div class="section"><div class="section-head"><h2>Your accounts</h2>${btn({ label: "Connect", ic: "plus", kind: "ghost sm", action: "connect" })}</div>${state.accounts.map(ownRow)}</div>
    ${state.gifts.received.length ? html`<div class="section"><div class="section-head"><h2>People give you</h2></div>${state.gifts.received.map(sharedRow)}</div>` : ""}
    ${chainCard()}`;
}

function incomingCard(r) {
  const max = r.room_ok === false ? 0 : floor5(num(r.max_give) ?? num(r.amount));
  const unit = r.unit === "usd" ? "$" : "%"; const fmt = (v) => (unit === "$" ? `$${v}` : `${v}%`);
  const d = state.draft[r.ask_id] || (state.draft[r.ask_id] = { amount: Math.min(floor5(num(r.amount)), max) });
  return html`<div class="card u-askcard">
    <div class="row u-p0 u-start"><span class="avatar" aria-hidden="true">${initials(r.asker.name)}</span>
      <span class="grow"><span class="title u-block u-wrap">${first(r.asker.name)} asks: can I get ${amt(r.amount, r.unit)} of your ${r.account_label} ${every(r.window_label)}?</span><span class="sub">${r.duration === "until_stopped" ? "Until you stop it" : `For ${DUR[r.duration]}`} · ${ago(r.created_at)}</span></span></div>
    ${r.message ? html`<p class="note">"${r.message}"</p>` : ""}
    ${max < 5 ? html`<p class="hint">Nothing left to give</p>`
      : html`<div class="field"><div class="kv"><label for="g-${r.ask_id}">Give ${first(r.asker.name)}</label><span class="mid-pct" data-out="g-${r.ask_id}">${fmt(d.amount)}</span></div>
      <input type="range" id="g-${r.ask_id}" min="5" max="${max}" step="5" value="${d.amount}" data-bind="grant" data-arg="${r.ask_id}" data-unit="${unit}"></div>`}
    <div class="actions">${btn({ label: "No thanks", kind: "sm", action: "decline", arg: r.ask_id })}${max < 5 ? btn({ label: NO_ROOM, kind: "sm", action: "grant", arg: r.ask_id, disabled: true })
      : html`<button type="button" class="btn primary sm" data-action="grant" data-arg="${r.ask_id}" data-out="gb-${r.ask_id}">Yes, give ${fmt(d.amount)}</button>`}</div>
  </div>`;
}

function requestsScreen() {
  const st = { open: ["accent", "hourglass", "Waiting"], yes: ["ok", "circle-check", "Said yes"], no: ["", "circle-x", "Said no"], expired: ["", "circle-x", "Expired"], closed: ["", "circle-x", "Closed"] };
  if (!inTeam()) return html`${notices()}${noTeam()}`;
  const incoming = state.asks.incoming.filter((r) => r.status === "open");
  const all = byAsk(state.askable); const full = openAsks().length >= 5;
  return html`${notices()}
    <div class="section"><div class="section-head"><h2>Ask someone in ${group()}</h2>${all.length ? btn({ label: "Ask", ic: "plus", kind: "ghost sm", action: "ask-pick", title: "Ask for tokens", disabled: full }) : ""}</div>
      ${full ? html`<p class="hint">${FIVE_ASKS}</p>` : ""}
      ${all.length ? html`${all.slice(0, TOP).map(askRow)}${all.length > TOP ? btn({ label: `See all ${all.length}`, kind: "ghost sm", action: "ask-pick" }) : ""}`
        : html`<p class="hint">Nobody in ${group()} is sharing yet.</p>`}</div>
    ${incoming.length ? html`<div class="section"><div class="section-head"><h2>People asking you</h2></div>${incoming.map(incomingCard)}</div>` : ""}
    ${state.asks.outgoing.length ? html`<div class="section"><div class="section-head"><h2>You asked</h2></div>
      ${state.asks.outgoing.map((o) => { const [tone, ic, label] = st[o.status] || st.closed;
        return html`<div class="card"><div class="row u-start">${logoOf(o.provider_name || o.account_label)}
          <span class="grow"><span class="title u-block">${o.account_label}</span><span class="sub">You asked ${first(o.owner.name)} for ${amt(o.amount, o.unit)} ${every(o.window_label)} · ${ago(o.created_at)}</span>
            ${o.message ? html`<p class="sub u-mt1">"${o.message}"</p>` : ""}</span>
          <span class="badge ${tone}">${icon(ic)}${label}</span></div></div>`; })}</div>` : ""}`;
}

function settingsScreen() {
  const theme = (t, l) => html`<button type="button" aria-pressed="${state.theme === t}" data-action="theme" data-arg="${t}">${l}</button>`;
  const me = state.me || {}; const s = state.status || {};
  return html`
    <div class="card">
      <div class="u-pad-bar u-pt chips"><span class="badge">${group()}</span><span class="hint u-ml1">You see and share only inside your group</span></div>
      <div class="accounts">${(s.accounts?.length ? s.accounts : [{ id: "", name: me.name, host: s.host, active: true }]).map((a) => accountRow(a))}</div>
      ${addRow()}
      <button type="button" class="row row-btn bordered" data-action="signout"><span class="grow"><span class="title u-block">Sign out</span></span>${icon("logout")}</button></div>
    <div class="section"><div class="card">
      <div class="row"><span class="grow"><span class="title u-block">API key and tool setup</span><span class="sub">Tools connect to the server directly. Keys and setup are on the website.</span></span><button type="button" class="btn sm" data-action="page" data-arg="api-access">${icon("external-link")}Open</button></div></div></div>
    <div class="section"><div class="section-head"><h2>General</h2></div><div class="card">
      <label class="row"><span class="grow">Open at login</span><input type="checkbox" class="switch" ${s.autostart ? "checked" : ""} data-action="autostart"></label>
      <div class="u-px3">${PREFS.map(([k, l, sub]) => sw(k, l, sub))}</div>
      <label class="field u-pad-row"><span class="title">Device name</span><span class="sub">Shown in your devices list on the website from the next sign-in</span><input class="input" id="device-label" data-bind="device" maxlength="64" value="${s.device_label || s.os_name || ""}" aria-label="Device name">${mark("device")}</label>
      <button class="row row-btn" data-action="rerun"><span class="grow"><span class="title u-block">Run setup again</span><span class="sub">Server and sign-in</span></span>${icon("chevron-right")}</button>
      <div class="row"><span class="grow" id="theme-l">Theme</span><div class="seg u-w260" role="group" aria-labelledby="theme-l">${theme("system", "System")}${theme("light", "Light")}${theme("dark", "Dark")}${theme("contrast", "High contrast")}</div></div>
    </div></div>
    <div class="section"><div class="card">
      <div class="row"><span class="grow"><span class="title u-block">Usage metrics</span><span class="sub">Your and your group's requests, tokens and costs, in the browser</span></span><button type="button" class="btn sm" data-action="page" data-arg="metrics">${icon("external-link")}Open</button></div>
    </div></div>`;
}

/* ---------- sheets ---------- */
// Connect sheet (desktop-client "Connect a subscription"): search, two groups, "More providers" for multi-field setups.
const matches = (x, q) => !q || x.name.toLowerCase().includes(q) || x.id.toLowerCase().includes(q);
function providerList(s) {
  const q = (s.q || "").trim().toLowerCase();
  const all = state.providers || [];
  const plan = all.filter((x) => x.login !== "api_key" && matches(x, q));
  const keyed = all.filter((x) => x.login === "api_key");
  const hidden = keyed.filter((x) => x.straightforward === false);
  const keys = keyed.filter((x) => (s.more || x.straightforward !== false) && matches(x, q));
  const pick = (x) => html`<button type="button" data-action="pick" data-arg="${x.id}" data-pick>${logoOf(x.name, x.id)}${x.name}</button>`;
  const group = (title, id, list) => pickGroup(title, id, list.map(pick));
  const more = !s.more && hidden.length ? btn({ label: "More providers", kind: "ghost sm", action: "more-providers" }) : "";
  if (!plan.length && !keys.length) return html`<p class="hint" role="status">No provider matches '${(s.q || "").trim()}'</p>${more}`;
  return html`${group("Sign in with your plan", "pg-plan", plan)}${group("Use an API key", "pg-key", keys)}${more}`;
}
// One picker grid section (Connect an account, Ask for tokens, the spare tokens list): heading + grid.
const pickGroup = (title, id, items) => (items.length ? html`<div class="field" role="group" aria-labelledby="${id}"><h3 class="label" id="${id}">${title}</h3><div class="provider-pick">${items}</div></div>` : "");
const hits = (q, ...texts) => !q || texts.some((t) => String(t || "").toLowerCase().includes(q));
// Ask for tokens (desktop-client "Ask picker"): home group first, then one section per ask-only group.
function askList(s) {
  const q = (s.q || "").trim().toLowerCase(); const full = openAsks().length >= 5;
  const all = byAsk(state.askable).filter((x) => hits(q, x.label, x.owner.name, x.provider_name));
  const sub = (x) => (x.can_ask ? `${first(x.owner.name)} · ${Math.round(num(x.left_pct) ?? 0)}%`
    : `${first(x.owner.name)} · ${x.reason === "Needs sign-in" ? "signed out" : String(x.reason || "").toLowerCase()}`);
  const pick = (x) => html`<button type="button" data-action="ask-go" data-arg="${x.account_id}" data-pick ${!x.can_ask || full ? "disabled" : ""}>${logoOf(x.provider_name || x.label)}<span class="grow"><span class="title u-block">${x.label}</span><span class="sub">${sub(x)}</span></span></button>`;
  const home = all.filter((x) => !x.ask_only);
  const others = [...new Set(all.filter((x) => x.ask_only).map((x) => x.group_name))].sort();
  if (!all.length) return html`<p class="hint" role="status">No shared account matches</p>`;
  return html`${pickGroup(`Shared with you · ${home.length}`, "ag-home", home.map(pick))}${others.map((g, i) => pickGroup(`${g} · ask only`, `ag-${i}`, all.filter((x) => x.ask_only && x.group_name === g).map(pick)))}`;
}
// The spare tokens, read-only (desktop-client "Big teams show the top three": "<N> more").
function spareList(s) {
  const q = (s.q || "").trim().toLowerCase();
  const all = state.spare.filter((x) => hits(q, x.label, x.owner.name, x.provider_name));
  const item = (x) => html`<div class="item${x.needs_sign_in ? " off" : ""}">${logoOf(x.provider_name || x.label)}<span class="grow"><span class="title u-block">${x.label}</span><span class="sub">${first(x.owner.name)} · ${x.needs_sign_in ? "signed out" : x.left_pct == null ? "usage unknown" : `${Math.round(x.left_pct)}%`}</span></span></div>`;
  if (!all.length) return html`<p class="hint" role="status">No shared account matches</p>`;
  return pickGroup(`In the spare tokens · ${all.length}`, "sg", all.map(item));
}
const PICKERS = { connect: ["provider-q", "provider-list", (s) => providerList(s)], "ask-pick": ["ask-q", "ask-list", askList], "spare-all": ["ask-q", "ask-list", spareList] };
// What was typed (`s.fields`, kept in memory while the sheet is open) survives every redraw, also after an error.
function connectField(f, p, typed = "") {
  const id = `cf-${f.name}`; const label = `${f.label}${f.required ? "" : " (optional)"}`;
  const hint = f.name === "api_key" && p.key_hint ? p.key_hint : f.hint;
  const desc = hint ? html`<span class="hint" id="${id}-h">${hint}</span>` : "";
  const aria = hint ? html` aria-describedby="${id}-h"` : "";
  const input = f.kind === "select"
    ? html`<select class="input" id="${id}" data-field="${f.name}"${aria}>${(f.options || []).map((o) => html`<option value="${o}" ${o === typed ? "selected" : ""}>${o}</option>`)}</select>`
    : f.kind === "json"
      ? html`<textarea class="input" id="${id}" data-field="${f.name}" rows="3" autocomplete="off" spellcheck="false"${aria} placeholder="Paste the JSON file, or choose it below">${typed}</textarea><input class="input" type="file" accept=".json,application/json" data-json-for="${id}" aria-label="Choose ${f.label} file">`
      : html`<input class="input" id="${id}" data-field="${f.name}" type="${f.kind === "secret" ? "password" : f.kind === "url" ? "url" : "text"}" value="${typed}" autocomplete="off"${aria}${f.name === "api_key" && p.api_key_prefix ? html` placeholder="${p.api_key_prefix}..."` : ""}>`;
  return html`<label class="field" for="${id}"><span class="label">${label}</span>${input}${desc}</label>`;
}
const focusSearch = (id = "provider-q") => setTimeout(() => document.getElementById(id)?.focus());
// A re-render (data refresh, events) rebuilds the DOM: focus stays on the search or the provider it was on.
let sheetFocus = null;
document.addEventListener("focusin", (e) => {
  const t = e.target; sheetFocus = t.id === "provider-q" ? { q: true } : t.dataset?.pick !== undefined ? { pick: t.dataset.arg } : null;
});
new MutationObserver(() => {
  if (!sheetFocus || state.sheet?.type !== "connect" || state.sheet.provider || document.activeElement !== document.body) return;
  const el = sheetFocus.q ? document.getElementById("provider-q") : document.querySelector(`#provider-list [data-pick][data-arg="${CSS.escape(sheetFocus.pick)}"]`);
  if (!el) return;
  el.focus();
  if (sheetFocus.q) el.setSelectionRange(el.value.length, el.value.length);
}).observe(document.getElementById("root"), { childList: true });
function sheet() {
  const s = state.sheet; if (!s) return "";
  let body;
  if (s.type === "finish") {
    const a = s.account && (state.status?.accounts || []).find((x) => x.id === s.account);
    body = html`<div class="sheet-head"><h2 id="sheet-t">Finish in your browser</h2></div>
      ${s.error ? html`<p class="hint error" role="alert">${s.error}</p>` : html`<div class="spinner" role="status" aria-label="Waiting"></div>`}
      <p class="muted">${a ? `${a.name || "Your account"} · ${a.host}` : `Sign in with the other account. ${first(state.me?.name)} stays signed in until it's done.`}</p>
      <div class="actions">${a?.ended ? btn({ label: "Remove account", ic: "trash", kind: "ghost danger-text", action: "remove-account", arg: a.id }) : ""}${btn({ label: s.error ? "Close" : "Cancel", kind: "ghost", action: "close" })}</div>`;
  } else if (s.type === "page-login") {
    // A sign-in started on the website (desktop-client "Sign-in started on the website"): asked before anything opens.
    const p = s.info; const line = (k, v) => html`<div class="kv"><span>${k}</span><b class="u-text">${v}</b></div>`;
    body = html`<div class="sheet-head"><h2 id="sheet-t">${p ? `Sign in${p.sign_in_again ? " again" : ""} to ${p.provider_name}?` : "Sign in from the website"}</h2></div>
      ${p ? html`<div class="card u-pad-row">${line("Account", p.account_name)}${line("For", p.group_name || "All groups")}${line("Server", state.status?.host)}</div>` : s.error ? "" : html`<div class="spinner" role="status" aria-label="Loading"></div>`}
      ${s.error ? html`<p class="hint error" role="alert">${s.error}</p>` : p ? html`<p class="hint">Continue only if you just started this on the website.</p>` : ""}
      <div class="actions">${btn({ label: s.error ? "Close" : "Cancel", kind: "ghost", action: "close" })}${p && !s.error ? btn({ label: "Continue", ic: "external-link", kind: "primary", action: "page-login-go", disabled: s.busy }) : ""}</div>`;
  } else if (s.type === "request") {
    const x = state.askable.find((y) => y.account_id === s.account); const who = first(x.owner.name);
    const usd = x.unit === "usd"; const fmt = (v) => (usd ? `$${v}` : `${v}%`); const per = usd ? "every week" : every(x.window_label);
    body = html`<div class="sheet-head"><h2 id="sheet-t">Ask ${who}</h2>${btn({ ic: "x", kind: "ghost", action: "close", title: "Close" })}</div>
      <div class="row card">${logoOf(x.provider_name || x.label)}<span class="grow"><span class="title u-block">${x.label}</span><span class="sub">${x.owner.name}</span></span></div>
      <div class="field"><div class="kv u-baseline"><label for="rq-pct">${cap(per)}</label><span class="big-pct" data-out="rq-pct">${fmt(s.amount)}</span></div>
        <input type="range" id="rq-pct" min="5" max="${Math.max(5, floor5(num(x.max_amount)))}" step="5" value="${s.amount}" data-bind="req" data-unit="${usd ? "$" : "%"}"></div>
      <div class="field"><span class="label" id="dur-l">How long</span><div class="seg" role="group" aria-labelledby="dur-l">${Object.entries(DUR).map(([k, l]) => html`<button type="button" aria-pressed="${s.duration === k}" data-action="duration" data-arg="${k}">${l}</button>`)}</div></div>
      <label class="field"><span class="label">Message (optional)</span><textarea class="input" placeholder="What do you need it for?" maxlength="200" data-bind="note">${s.note}</textarea></label>
      <div class="actions">${btn({ label: "Back", kind: "ghost", action: "ask-pick", arg: s.q || "" })}${btn({ label: "Send", kind: "primary", action: "send-request", disabled: s.note.length > 200 })}</div>`;
  } else if (s.type === "ask-pick" || s.type === "spare-all") {
    const ask = s.type === "ask-pick";
    body = html`<div class="sheet-head"><h2 id="sheet-t">${ask ? "Ask for tokens" : "Group's spare tokens"}</h2>${btn({ ic: "x", kind: "ghost", action: "close", title: "Close" })}</div>
      <label class="field"><span class="label">Search accounts</span><input class="input" id="ask-q" type="search" placeholder="Account, owner or provider" autocomplete="off" value="${s.q || ""}" data-bind="ask-q" aria-controls="ask-list"></label>
      <div id="ask-list" class="field u-gap3 scroll">${ask ? askList(s) : spareList(s)}</div>`;
  } else if (s.type === "connect") {
    const p = state.providers.find((x) => x.id === s.provider);
    const re = s.relogin ? state.accounts.find((a) => a.id === s.relogin) : null; // sign in again: no picker to go back to
    const back = re ? btn({ label: s.phase === "failed" ? "Close" : "Cancel", kind: "ghost", action: "close" }) : btn({ label: "Back", kind: "ghost", action: "pick", arg: "" });
    // No fee at connect: it comes from the detected plan (owner may correct it later as "Plan fee").
    const again = p && p.sign_in_site && state.accounts.some((a) => a.provider === p.id);
    const money = p && !re ? html`<label class="field"><span class="label">Name (optional)</span><input class="input" id="acct-name" data-sheet="name" maxlength="40" autocomplete="off" placeholder="${nextName(p)}" value="${s.name ?? ""}"></label>
      ${again ? html`<p class="hint">To add another ${p.name} account, sign out of ${p.sign_in_site} in your browser first, or use another browser profile.</p>` : ""}
      ${p.needs_weekly_budget ? html`<label class="field"><span class="label">Weekly budget in dollars</span><input class="input" id="budget" data-sheet="budget" inputmode="numeric" autocomplete="off" aria-describedby="budget-h" value="${s.budget ?? ""}"><span class="hint" id="budget-h">What you plan to spend per week. Whole dollars, for example 100.</span></label>` : ""}` : "";
    const err = s.error ? html`<p class="hint error" role="alert">${s.error}</p>` : "";
    body = html`<div class="sheet-head"><h2 id="sheet-t">${re ? `Sign in again to ${re.label}` : p ? `Connect ${p.name}` : "Connect an account"}</h2>${btn({ ic: "x", kind: "ghost", action: "close", title: "Close" })}</div>
      ${!p ? html`<p class="hint">Pick the subscription or API you own. You decide later how much others may use.</p>
          <label class="field"><span class="label">Search providers</span><input class="input" id="provider-q" type="search" placeholder="Search providers" autocomplete="off" value="${s.q || ""}" data-bind="provider-q" aria-controls="provider-list"></label>
          <div id="provider-list" class="field u-gap3">${providerList(s)}</div>`
        : s.phase === "browser" ? html`<div class="empty u-p3"><div class="spinner" role="status" aria-label="Waiting"></div><p>Sign in to ${p.name} in the browser window that just opened${re?.provider_email ? `, with ${re.provider_email}` : ""}. KeyConnect stores the login on the server, never on this computer.</p></div>
          ${s.authUrl ? html`<p class="hint">Signed in to ${p.sign_in_site || p.name} with another account? Open this link in a private window.</p>` : ""}${err}
          <div class="actions">${back}${s.authUrl ? html`${btn({ label: "Copy sign-in link", ic: "copy", action: "login-copy" })}${btn({ label: "Open browser", ic: "external-link", action: "login-open" })}` : ""}</div>`
        : s.phase === "failed" ? html`<div class="empty u-p3"><h3>${re ? "Not signed in" : "Not connected"}</h3><p class="error" role="alert">${s.error}</p></div>
          <div class="actions">${back}${btn({ label: "Try again", ic: "refresh", kind: "primary", action: "connect-go" })}</div>`
        : s.phase === "device" ? html`<p class="hint">Open ${s.device.verification_uri} and enter this code:</p><div class="code" aria-label="Device code">${s.device.user_code}</div>${err}
          <div class="actions">${back}${btn({ label: "Copy and open", ic: "copy", action: "device-open" })}</div>`
        : p.login === "api_key" ? html`${(p.fields?.length ? p.fields : [{ name: "api_key", label: "API key", kind: "secret", required: true }]).map((f) => connectField(f, p, s.fields?.[f.name]))}${money}
          <p class="hint">For pay-per-token keys you share a dollar amount per week instead of a percentage.</p>${err}
          <div class="actions">${back}${btn({ label: "Connect", kind: "primary", action: "connect-go" })}</div>`
        : html`${money}<p class="hint">KeyConnect stores the login on the server, never on this computer.</p>${err}<div class="actions">${back}${s.codeOffer ? btn({ label: "Use a code instead", action: "connect-go", arg: "code" }) : ""}${btn({ label: "Continue", kind: "primary", action: "connect-go" })}</div>`}`;
  }
  const tall = s.type === "ask-pick" || s.type === "spare-all" ? " tall" : "";
  return html`<div class="scrim" data-action="close"></div><div class="sheet${tall}" role="dialog" aria-modal="true" aria-labelledby="sheet-t">${body}</div>`;
}

/* ---------- shell ---------- */
function windowView() {
  const s = state.status || {};
  const link = s.pending_link;
  if (state.screen === "setup" || state.add || (link && link.kind !== "confirm")) return html`<div class="window app" role="application" aria-label="KeyConnect setup">${setup()}</div>`;
  const main = { accounts: accountsScreen, requests: requestsScreen, settings: settingsScreen }[state.screen]();
  const title = { settings: "Settings" }[state.screen];
  const back = { settings: "accounts" }[state.screen];
  return html`<div class="window popover app" role="application" aria-label="KeyConnect">
    ${head(title || "KeyConnect", back)}${title ? "" : tabs()}
    <main class="body" id="body" tabindex="0" aria-label="${state.screen === "requests" ? "Asks" : state.screen === "settings" ? "Settings" : "Accounts"}">${main}</main>
    <div class="foot ${s.footer || ""}"><span class="dot" aria-hidden="true"></span><p class="u-ellipsis" data-testid="footer">${s.footer_text || ""}</p></div>
    ${sheet()}
    ${state.toast ? html`<div class="toast" role="status">${icon("circle-check")}${state.toast}</div>` : ""}
  </div>`;
}

// The shell holds a link from the website: its question comes up once the app's screens show and no other sheet is open.
function askPageLogin() {
  const login = state.status?.signin_link;
  if (!login || state.sheet || state.add || state.screen === "setup") return;
  const s = state.sheet = { type: "page-login" };
  api("GET", `/api/app/logins/${login}/page`).then((p) => { s.info = p; }, (e) => { s.error = errMsg(e); }).then(() => { if (state.sheet === s) render(); });
}
let toastTimer;
function render() {
  askPageLogin();
  const scroll = document.getElementById("body")?.scrollTop || 0;
  document.documentElement.dataset.theme = resolveTheme(state.theme);
  const root = document.getElementById("root");
  root.innerHTML = toString(windowView());
  // Dynamic sizes through CSSOM (allowed by the CSP, unlike inline style attributes).
  root.querySelectorAll("[data-w]").forEach((el) => { el.style.width = `${el.dataset.w}%`; });
  root.querySelectorAll("[data-l]").forEach((el) => { el.style.left = `${el.dataset.l}%`; });
  const b = document.getElementById("body"); if (b) b.scrollTop = scroll;
}
const toast = (msg) => { state.toast = msg; render(); clearTimeout(toastTimer); toastTimer = setTimeout(() => { state.toast = null; render(); }, 2600); };
const errMsg = (e) => (e?.type === "keyconnect_no_room" ? NO_ROOM : e?.message || "That did not work. Try again.");

/* ---------- data ---------- */
const takeQueue = (q) => { state.spare = q.spare || []; state.low = q.low || null; state.spareMovable = !!q.spare_movable; return q.items || []; };
let loadedAt = 0;
async function load() {
  loadedAt = Date.now();
  const get = (path, key, map = (x) => x) => api("GET", path).then((v) => { state[key] = map(v); }).catch(() => {});
  await Promise.all([get("/api/app/me", "me", (m) => { state.prefs = { ...state.prefs, ...m.notifications }; return m; }), get("/api/app/providers", "providers")]);
  // No home team: the group routes answer 403, so they are not called (desktop-client "More than one team without a home").
  if (inTeam()) {
    await Promise.all([
      get("/api/app/accounts", "accounts"), get("/api/app/gifts", "gifts"),
      get("/api/app/queue", "queue", takeQueue),
      get("/api/app/group/accounts", "askable"), get("/api/app/asks", "asks"),
    ]);
  } else Object.assign(state, { accounts: [], gifts: { received: [], given: [] }, queue: [], spare: [], low: null, askable: [], asks: { incoming: [], outgoing: [] } });
  render();
}

async function applyStatus(s) {
  const was = state.status;
  state.status = s;
  if (was?.signed_in && !s.signed_in) { state.signin = "idle"; state.signinAccount = null; } // nobody waits for an older sign-in
  if (s.signin_link && s.signin_link !== was?.signin_link && state.sheet?.type !== "finish") state.sheet = null;
  // The stored session came back after start (desktop-keep-login): leave the Sign in step it was waiting on, also while
  // a sign-in waits in the browser (the keychain was opened meanwhile).
  const resumed = !s.setup && s.signed_in && !was?.signed_in && state.screen === "setup";
  if (s.setup && state.screen !== "setup") { state.screen = "setup"; state.step = s.pending_link || !s.server ? 0 : was ? 1 : 0; }
  else if (resumed) { state.screen = "accounts"; state.step = 0; render(); return load(); }
  render();
}

/* ---------- events ---------- */
const moveQueue = async (i, j) => {
  const items = queueShown(); const last = state.spareMovable ? items.length : items.length - 1; // spare fixed last
  if (j < 0 || j >= last || i >= last) return;
  [items[i], items[j]] = [items[j], items[i]];
  const prev = state.queue; state.queue = items; state.queueNote = ""; render();
  try { state.queue = takeQueue(await api("PUT", "/api/app/queue", { items })); } catch (e) {
    state.queue = prev;
    if (![400, 409].includes(e?.status)) return errMsg(e);
    // desktop-client "Move refused": the server's order again, with a note
    try { state.queue = takeQueue(await api("GET", "/api/app/queue")); } catch { /* keep the old order */ }
    state.queueNote = "Your queue changed elsewhere. This is the current order.";
  }
};
const dollars = (v, { whole } = {}) => {
  const t = String(v ?? "").trim().replace(/^\$/, "").replace(/,/g, "");
  if (t === "") return null;
  if (!/^\d+(\.\d{1,2})?$/.test(t) || (whole && !/^\d+$/.test(t))) return NaN;
  return Number(t);
};
// The real outcome of a provider login (desktop-client "Sign-in outcome in the app"): success names the account and
// the email the provider returned; a failure stays in the sheet until dismissed, with "Try again".
const SIGNED_IN_AGAIN = "Signed in again. Sharing and gifts are unchanged.";
const connected = (p, r) => `Connected as '${r?.account_label || p.name}'${r?.account_email ? ` (${r.account_email})` : ""}. Not shared until you choose.`;
const notConnected = (st, expired = "This sign-in expired. Start again.") =>
  st.message || (st.status === "expired" ? expired : st.status === "denied" ? "Sign-in was denied" : "Sign-in did not finish");
async function pollDevice(loginId, interval) {
  for (;;) {
    await new Promise((r) => setTimeout(r, Math.max(2, interval) * 1000));
    if (state.sheet?.loginId !== loginId) return;
    let st; try { st = await api("GET", `/api/app/logins/${loginId}`); } catch { continue; }
    if (st.status === "pending") continue;
    if (st.status === "done") { const s = state.sheet; const p = state.providers.find((x) => x.id === s.provider); state.sheet = null; await load(); return toast(s.relogin ? SIGNED_IN_AGAIN : connected(p, st)); }
    Object.assign(state.sheet, { phase: "failed", error: notConnected(st, "The code expired, start again") });
    return render();
  }
}

// A browser sign-in while signed in (Add account, a row showing "Sign in"): "Finish in your browser" over the current
// screen; the current account stays active until it is done (desktop-client "Add account").
async function finish(args, account) {
  state.sheet = { type: "finish", account }; render();
  try { await call("sign_in", args); } catch (e) {
    if (state.sheet?.type === "finish") { state.sheet.error = String(e?.message || e); render(); }
    return;
  }
  if (state.sheet?.type !== "finish") return;
  state.sheet = null; state.screen = "accounts"; await load();
  return `Signed in as ${state.me?.name || ""}`;
}
// "Connect to <host>?" / "Switch to <host>?" answered (desktop-client "Switching to another server").
async function linkAnswer(yes, account) {
  let r;
  try { r = await call("answer_link", { yes, ...(account ? { account } : {}) }); } catch (e) { return String(e?.message || e); }
  if (!yes) { if (state.screen === "setup") state.step = 0; return; }
  if (r?.signin && r.account) {
    // The linked account's session is gone: its own sign-in on its server (desktop-client "A failed switch keeps
    // the current account").
    if (signedIn()) return finish({ account: r.account, fresh: true }, r.account);
    state.signinAccount = r.account; return actions.signin({ account: r.account, fresh: true });
  }
  if (r?.signin) {
    if (signedIn()) return finish({ address: r.signin, fresh: true });
    state.step = 1; return actions.signin(); // Connect was the confirmation: no second click
  }
  if (r?.signin === undefined && r?.ok) { state.sheet = null; state.screen = "accounts"; state.step = 0; await load(); }
}

const actions = {
  // gate-tray-menu-before-setup: app screens wait for setup and sign-in; only "signin" may move the wizard.
  go: (s) => { if (state.status?.setup && s !== "signin") return; if (s === "connect") return actions.connect(); if (s === "ask") { state.screen = "requests"; return actions["ask-pick"](); } if (s === "signin") { state.screen = "setup"; state.step = 1; return; } if (s.startsWith("relogin:")) return actions.relogin(s.slice(8)).then((m) => (m ? toast(m) : render())); state.screen = s; state.sheet = null; },
  toggle: (id) => { state.open[id] = !state.open[id]; delete state.draft[id]; },
  link: async (yes) => linkAnswer(yes === "yes"),
  step: async (n) => {
    n = +n; state.setupError = "";
    if (state.step === 0 && n === 1) {
      const address = document.getElementById("server-addr")?.value || "";
      try { await call("check_server", { address }); } catch (e) { state.setupError = String(e?.message || e); focusSearch("server-addr"); return; }
    }
    state.step = n;
  },
  // Sign-in from the wizard or the signed-out screen; `state.other` is the "Other server" field there.
  signin: async (args) => {
    state.signin = "waiting"; state.setupError = ""; render();
    const first = !state.status?.onboarded;
    const other = state.other?.other ? { address: state.other.value, fresh: true } : {};
    try {
      await call("sign_in", { fresh: false, ...other, ...(args || {}) });
      if (state.signin !== "waiting") return;
      state.signin = "idle"; state.signinAccount = null; state.other = null;
      state.screen = "accounts"; state.step = 0; await load();
      if (first) return `Setup done. KeyConnect is in the ${doc.dataset.look === "mac" ? "menu bar" : "system tray"}.`;
    }
    catch (e) { if (state.signin === "waiting") { state.signin = "idle"; state.signinAccount = null; if (state.screen === "setup") state.setupError = String(e?.message || e); } }
  },
  "signin-first": () => actions.signin({ address: suggested() }),
  "other-first": () => { state.setupError = ""; state.addr = ""; focusSearch("server-addr"); },
  "first-back": () => { state.setupError = ""; state.addr = undefined; },
  "signin-cancel": async () => { state.signin = "idle"; state.signinAccount = null; await call("sign_in_cancel"); },
  "other-server": () => {
    state.setupError = "";
    const f = state.add || (state.other ||= { other: false, value: state.status?.server || "" });
    f.other = true; f.value ||= state.status?.server || "";
    focusSearch(state.add ? "add-addr" : "signin-addr");
  },
  "other-back": () => { state.setupError = ""; state.other = null; },
  "clear-server": () => { const f = state.add || state.other; f.value = ""; focusSearch(state.add ? "add-addr" : "signin-addr"); },
  // desktop-client "Add account": over Settings while signed in, else from the signed-out screen.
  "add-account": () => { state.setupError = ""; state.add = { other: false, value: state.status?.server || "" }; },
  "add-back": () => { state.setupError = ""; state.add = null; },
  "add-go": async () => {
    const f = state.add; const args = { fresh: true, ...(f.other ? { address: f.value } : {}) };
    state.add = null;
    if (!signedIn()) return actions.signin(args);
    return finish(args);
  },
  // Tap on an account row (desktop-client "Switch between accounts"): its stored session resumes, or its sign-in starts.
  switch: async (id) => {
    let r;
    try { r = await call("switch_account", { id }); } catch (e) { return String(e?.message || e); }
    if (r?.signin) {
      if (!signedIn()) { state.signinAccount = id; return actions.signin({ account: id, fresh: true }); }
      return finish({ account: id, fresh: true }, id);
    }
    state.sheet = null; state.screen = "accounts"; state.step = 0; await load();
  },
  "remove-account": async (id) => {
    if (state.sheet?.type === "finish" || state.signin === "waiting") { state.signin = "idle"; state.signinAccount = null; state.sheet = null; await call("sign_in_cancel"); }
    try { await call("remove_account", { id }); } catch (e) { return String(e?.message || e); }
    return "Account removed";
  },
  "link-pick": async (id) => linkAnswer(true, id),
  "use-local": () => { state.addr = state.local; focusSearch("server-addr"); },
  rerun: async () => { await call("rerun_setup"); state.screen = "setup"; state.step = 0; state.addr = undefined; },
  // Names the account on screen, so a switch that finished meanwhile cannot sign out another one.
  signout: async () => { const a = (state.status?.accounts || []).find((x) => x.active); await call("sign_out", a ? { account: a.id } : {}); state.screen = "setup"; state.step = 0; },
  request: (id, q = "") => { const x = state.askable.find((y) => y.account_id === id); if (!x) return; state.sheet = { type: "request", account: id, amount: Math.min(20, Math.max(5, floor5(num(x.max_amount)))), duration: "1w", note: "", q }; },
  "ask-pick": (q) => { if (!inTeam()) return; state.sheet = { type: "ask-pick", q: typeof q === "string" ? q : "" }; focusSearch("ask-q"); },
  "ask-go": (id) => actions.request(id, state.sheet?.q || ""),
  "spare-all": () => { state.sheet = { type: "spare-all", q: "" }; focusSearch("ask-q"); },
  "toggle-spare": () => { state.open.spare = !state.open.spare; },
  "dismiss-low": () => { if (state.low) localStorage.setItem("kc-low-dismissed", lowKey(state.low)); },
  duration: (x) => { state.sheet.duration = x; },
  "send-request": async () => {
    const s = state.sheet; const x = state.askable.find((y) => y.account_id === s.account);
    try { await api("POST", "/api/app/asks", { account_id: s.account, amount: s.amount, duration: s.duration, message: s.note || null }); }
    catch (e) { return errMsg(e); }
    state.sheet = null; await load(); return `Sent. ${first(x.owner.name)} gets a notification.`;
  },
  connect: () => { state.sheet = { type: "connect", provider: "", q: "" }; focusSearch(); },
  // Sign in again (row button, "needs login" notification): the Connect login for this account, same provider account.
  relogin: async (id) => {
    state.screen = "accounts"; state.sheet = null;
    const a = state.accounts.find((x) => x.id === id);
    if (!a || !state.providers.some((p) => p.id === a.provider)) return;
    state.sheet = { type: "connect", provider: a.provider, relogin: id, phase: "" };
    return actions["connect-go"]();
  },
  pick: (id) => { const s = state.sheet || {}; state.sheet = { type: "connect", provider: id, q: s.q || "", more: s.more }; if (!id) focusSearch(); },
  "more-providers": () => { state.sheet.more = true; focusSearch(); },
  "connect-go": async (how) => {
    const s = state.sheet; const p = state.providers.find((x) => x.id === s.provider);
    const budget = dollars(document.getElementById("budget")?.value, { whole: true });
    s.budget = document.getElementById("budget")?.value; s.name = document.getElementById("acct-name")?.value ?? s.name;
    if (!s.relogin && p.needs_weekly_budget && !(Number.isInteger(budget) && budget >= 1 && budget <= 100000)) { s.error = "Enter a weekly budget in whole dollars from $1 to $100,000"; return; }
    s.error = "";
    const label = (s.name || "").trim();
    const money = s.relogin ? { account_id: s.relogin } : { ...(label ? { label } : {}), ...(p.needs_weekly_budget ? { weekly_budget_usd: budget } : {}) };
    try {
      if (p.login === "api_key") {
        const fields = Object.fromEntries([...document.querySelectorAll("[data-field]")].map((el) => [el.dataset.field, el.value]).filter(([, v]) => v.trim() !== ""));
        await api("POST", "/api/app/accounts", { provider_id: p.id, fields, ...money });
      } else {
        const code = how === "code"; s.codeOffer = false; s.authUrl = ""; s.phase = !code && p.login === "browser" ? "browser" : ""; render();
        const r = await call("connect_login", { body: { provider_id: p.id, ...money, ...(code ? { use_device_code: true } : {}) }, deviceCode: !!p.device_code_fallback });
        if (state.sheet !== s) return; // closed meanwhile
        if (r?.kind === "device") { Object.assign(s, { phase: "device", device: r.device, loginId: r.login_id }); pollDevice(r.login_id, r.device.interval_s); return; }
        if (r?.status && r.status !== "done") { Object.assign(s, { phase: "failed", error: notConnected(r) }); return; }
        state.sheet = null; await load(); return s.relogin ? SIGNED_IN_AGAIN : connected(p, r);
      }
    } catch (e) {
      if (state.sheet !== s) return;
      const keep = p.login === "api_key" || e?.port_busy; // the form stays: fix the key, or "Use a code instead"
      Object.assign(s, { phase: keep ? "" : "failed", error: errMsg(e) }); s.codeOffer = !!(e?.port_busy && e?.device_code); return;
    }
    state.sheet = null; await load(); return `${p.name} connected. Not shared until you choose.`;
  },
  "login-copy": () => { navigator.clipboard?.writeText(state.sheet.authUrl).catch(() => {}); return "Sign-in link copied"; },
  "login-open": () => { call("open_page", { page: "login", url: state.sheet.authUrl }); },
  "device-open": () => { navigator.clipboard?.writeText(state.sheet.device.user_code).catch(() => {}); call("open_page", { page: "device", url: state.sheet.device.verification_uri }); return "Code copied"; },
  "page-login-go": async () => {
    const s = state.sheet; s.busy = true; state.status.signin_link = null; render();
    let r;
    try { r = await call("answer_signin", { yes: true }); } catch (e) { r = { message: errMsg(e) }; }
    if (state.sheet !== s) return; // the browser and the website show the result
    if (r?.message) s.error = r.message; else state.sheet = null;
  },
  close: () => { if (state.sheet?.type === "page-login") { state.status.signin_link = null; call("answer_signin", { yes: false }); } if (state.sheet?.type === "finish" && !state.sheet.error) call("sign_in_cancel"); if (state.sheet?.loginId) api("DELETE", `/api/app/logins/${state.sheet.loginId}`).catch(() => {}); state.sheet = null; },
  revoke: async (arg) => {
    const [id, giftId] = arg.split(":"); const a = state.accounts.find((x) => x.id === id); const g = a.gifts_given.find((x) => x.gift_id === giftId);
    try { await api("DELETE", `/api/app/gifts/${giftId}`); } catch (e) { return errMsg(e); }
    await load(); return `${first(g.receiver.name)} no longer gets tokens from ${a.label}`;
  },
  disconnect: async (id) => {
    const a = state.accounts.find((x) => x.id === id);
    try { await api("DELETE", `/api/app/accounts/${id}`); } catch (e) { return errMsg(e); }
    await load(); return `${a.label} disconnected`;
  },
  rename: (id) => { const a = state.accounts.find((x) => x.id === id); state.rename = { id, value: a.label, error: "" }; focusRename(); },
  "rename-save": async (id) => {
    const r = state.rename; const a = state.accounts.find((x) => x.id === id); const name = (r?.value || "").trim();
    if (!r || name === a.label) { state.rename = null; return; }
    if (!name) { r.error = "Enter a name of 1 to 40 characters."; focusRename(); return; }
    try { await api("PATCH", `/api/app/accounts/${id}`, { label: name }); } catch (e) { r.error = errMsg(e); focusRename(); return; }
    state.rename = null; a.label = name; state.saved[`name-${id}`] = true; render(); flash(`name-${id}`); load();
  },
  "chain-up": (i) => moveQueue(+i, +i - 1),
  "chain-down": (i) => moveQueue(+i, +i + 1),
  grant: async (id) => {
    const r = state.asks.incoming.find((x) => x.ask_id === id); const amount = state.draft[id]?.amount;
    try { await api("POST", `/api/app/asks/${id}/answer`, { answer: "yes", amount }); } catch (e) { return errMsg(e); }
    state.asks.incoming = state.asks.incoming.filter((x) => x !== r); load();
    return `${first(r.asker.name)} now gets ${amt(amount, r.unit)} of ${named(r.account_label, r.provider_name)} ${every(r.window_label)}`;
  },
  decline: async (id) => {
    const r = state.asks.incoming.find((x) => x.ask_id === id);
    try { await api("POST", `/api/app/asks/${id}/answer`, { answer: "no" }); } catch (e) { return errMsg(e); }
    state.asks.incoming = state.asks.incoming.filter((x) => x !== r); load();
    return `Told ${first(r.asker.name)} no, nicely`;
  },
  theme: (t) => { state.theme = t; localStorage.setItem("kc-app-theme-pref", t); call("set_theme", { theme: t }); },
  "pref-save": async (k) => { state.prefs[k] = !state.prefs[k]; try { state.prefs = await api("PUT", "/api/app/me/notifications", state.prefs); } catch (e) { state.prefs[k] = !state.prefs[k]; return errMsg(e); } },
  autostart: async () => { const on = !state.status.autostart; await call("set_autostart", { on }); state.status = { ...state.status, autostart: on }; },
  page: (p) => { call("open_page", { page: p }); },
  dismiss: (n) => { call("dismiss_notice", { text: n }); },
};

document.addEventListener("click", async (e) => {
  const el = e.target.closest("[data-action]"); if (!el || el.disabled || el.tagName === "INPUT") return;
  const fn = actions[el.dataset.action]; if (!fn) return;
  const msg = await fn(el.dataset.arg); msg ? toast(msg) : render();
});
document.addEventListener("change", async (e) => {
  const el = e.target;
  if (el.tagName === "INPUT" && el.type === "checkbox" && el.dataset.action) { const msg = await actions[el.dataset.action](el.dataset.arg); msg ? toast(msg) : render(); }
  if (el.id === "device-label") saveDevice(el);
  const b = el.dataset?.bind; const id = el.dataset?.arg;
  if (b === "open") saveShare(id, "open", { sharing_enabled: el.checked });
  if (b === "spare") saveShare(id, "spare", { leftovers_enabled: el.checked });
  if (b === "limit") saveShare(id, "limit", { limit_pct: +el.value });
  if (b === "fee") saveFee(id, el);
});
// desktop-client "Settings save as you change them": each control saves on its own (switches and the slider on release,
// text fields on Enter or leaving them, the device name also 1 s after typing stops). The card shows the change at once;
// a refused or failed save puts the stored value back and says why next to the control.
const SHARE_FIELD = { open: "sharing_enabled", spare: "leftovers_enabled", limit: "limit_pct" };
const DRAFT_OF = { sharing_enabled: "open", leftovers_enabled: "spare", limit_pct: "limit" };
async function saveShare(id, key, body) {
  const a = state.accounts.find((x) => x.id === id); const field = SHARE_FIELD[key]; const was = a[field];
  a[field] = body[field]; // closing the popover right away keeps the change
  try { await api("PUT", `/api/app/accounts/${id}/sharing`, body); } catch (e) {
    a[field] = was; const d = state.draft[id]; if (d) d[DRAFT_OF[field]] = field === "limit_pct" ? was ?? d.limit : was;
    state.fail[`${key}-${id}`] = saveErr(e); render(); return;
  }
  flash(`${key}-${id}`);
  if (key === "open") render(); // the slider and leftovers switch show or hide
}
async function saveFee(id, el) {
  const a = state.accounts.find((x) => x.id === id); const d = state.draft[id];
  const stored = a.fee_by_owner ? a.fee_usd ?? "" : ""; const fee = dollars(el.value); const was = a.fee_by_owner ? num(a.fee_usd) : null;
  const back = (msg) => { el.value = stored; if (d) d.fee = stored; flash(`fee-${id}`, msg); };
  if (Number.isNaN(fee) || fee > 100000) return back("Enter a plan fee in dollars, like 20 or 19.99, or leave it empty");
  if (fee === was) return;
  try { await api("PATCH", `/api/app/accounts/${id}`, { fee_usd: fee }); } catch (e) { return back(saveErr(e)); }
  Object.assign(a, { fee_by_owner: fee !== null, fee_usd: fee === null ? a.fee_usd : fee.toFixed(2) });
  flash(`fee-${id}`);
}
let deviceTimer;
async function saveDevice(el) {
  clearTimeout(deviceTimer);
  const s = state.status; const shown = s.device_label || s.os_name || ""; const v = el.value;
  if (v === shown) return;
  try { await call("set_device_label", { label: v }); } catch (err) { el.value = shown; return flash("device", String(err?.message || err)); }
  state.status = { ...s, device_label: v.trim() ? v : "" };
  flash("device");
}
// Text fields: Enter saves (leaves the field), leaving the rename box saves it; in a server address it continues.
document.addEventListener("keydown", (e) => {
  const el = e.target;
  if (e.key === "Enter" && (el.dataset?.bind === "fee" || el.id === "device-label")) { e.preventDefault(); el.blur(); }
  if (e.key === "Enter" && ["addr", "add-addr", "signin-addr"].includes(el.dataset?.bind)) { e.preventDefault(); document.querySelector(".setup .actions .primary")?.click(); }
});
document.addEventListener("focusout", async (e) => {
  const r = state.rename;
  if (!r || e.target.id !== `rename-${r.id}`) return;
  const msg = await actions["rename-save"](r.id); msg ? toast(msg) : render();
});
document.addEventListener("input", (e) => {
  const el = e.target; const b = el.dataset.bind;
  if (state.sheet?.type === "connect") {
    if (el.dataset.field) (state.sheet.fields ||= {})[el.dataset.field] = el.value;
    if (el.dataset.sheet) state.sheet[el.dataset.sheet] = el.value;
  }
  if (!b) return;
  const v = el.type === "range" ? +el.value : el.value;
  const out = (k, t) => document.querySelectorAll(`[data-out="${k}"]`).forEach((n) => { n.textContent = t; });
  const fmt = (x) => (el.dataset.unit === "$" ? `$${x}` : `${x}%`);
  if (b === "limit") { state.draft[el.dataset.arg].limit = v; out(`lim-${el.dataset.arg}`, `${v}%`); out(`say-${el.dataset.arg}`, say(v, state.draft[el.dataset.arg].spare)); }
  if (b === "open" || b === "spare") { const d = state.draft[el.dataset.arg]; d[b] = el.checked; if (b === "spare") out(`say-${el.dataset.arg}`, say(d.limit, d.spare)); }
  if (b === "grant") { state.draft[el.dataset.arg].amount = v; out(`g-${el.dataset.arg}`, fmt(v)); out(`gb-${el.dataset.arg}`, `Yes, give ${fmt(v)}`); }
  if (b === "req") { state.sheet.amount = v; out("rq-pct", fmt(v)); }
  if (b === "note") { state.sheet.note = v; }
  if (b === "rename" && state.rename) { state.rename.value = v; }
  if (b === "fee") { state.draft[el.dataset.arg].fee = v; }
  if (b === "device") { clearTimeout(deviceTimer); deviceTimer = setTimeout(() => saveDevice(el), 1000); }
  if (b === "addr") state.addr = v;
  if (b === "add-addr" || b === "signin-addr") {
    const f = b === "add-addr" ? state.add : state.other; if (f) f.value = v;
    const go = document.querySelector(`[data-action="${b === "add-addr" ? "add-go" : "signin"}"]`);
    if (go) go.disabled = !v.trim();
  }
  if (b === "provider-q" || b === "ask-q") { const [, list, fn] = PICKERS[state.sheet.type]; state.sheet.q = v; const l = document.getElementById(list); if (l) l.innerHTML = toString(fn(state.sheet)); }
});
// Rename box: Enter saves, Escape cancels (and does not hide the popover).
const focusRename = () => setTimeout(() => { const el = document.getElementById(`rename-${state.rename?.id}`); if (el && document.activeElement !== el) { el.focus(); el.select(); } });
window.addEventListener("keydown", async (e) => {
  if (!state.rename || document.activeElement?.id !== `rename-${state.rename.id}`) return;
  if (e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); state.rename = null; render(); }
  else if (e.key === "Enter") { e.preventDefault(); const msg = await actions["rename-save"](state.rename.id); msg ? toast(msg) : render(); }
}, true);
// Connect sheet keys: arrows move through the search and the providers, Enter picks, Escape clears the search first.
window.addEventListener("keydown", (e) => {
  const pk = PICKERS[state.sheet?.type]; if (!pk || state.sheet.provider) return;
  const [qid, listId, fn] = pk;
  const q = document.getElementById(qid); if (!q) return;
  const opts = [...document.querySelectorAll(`#${listId} [data-pick]:not([disabled])`)];
  const i = opts.indexOf(document.activeElement);
  if (e.key === "Escape" && (document.activeElement === q || i >= 0) && q.value) {
    e.preventDefault(); e.stopImmediatePropagation(); q.value = ""; state.sheet.q = "";
    document.getElementById(listId).innerHTML = toString(fn(state.sheet)); q.focus();
  } else if (e.key === "ArrowDown" && (document.activeElement === q || i >= 0)) {
    e.preventDefault(); opts[Math.min(i + 1, opts.length - 1)]?.focus();
  } else if (e.key === "ArrowUp" && i >= 0) {
    e.preventDefault(); (i === 0 ? q : opts[i - 1]).focus();
  } else if (e.key === "Enter" && document.activeElement === q && opts.length) {
    e.preventDefault(); opts[0].click();
  }
}, true);
document.addEventListener("change", (e) => {
  const el = e.target; const to = el.dataset?.jsonFor; if (!to || !el.files?.[0]) return;
  el.files[0].text().then((t) => { const ta = document.getElementById(to); if (ta) { ta.value = t; ta.dispatchEvent(new Event("input", { bubbles: true })); } });
});
// Popover look per platform (desktop-client "Popover look per platform"): the shell says how it placed the window.
const doc = document.documentElement;
function placed(p) {
  if (!p) return;
  doc.dataset.look = p.look;
  doc.dataset.backdrop = p.translucent ? "translucent" : "opaque";
  doc.classList.remove("kc-enter"); void doc.offsetWidth; doc.classList.add("kc-enter");
}
// Escape closes a sheet, else the popover (not a plain Linux window).
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (state.sheet) { actions.close(); render(); } else if (doc.dataset.look && doc.dataset.look !== "plain") call("hide");
});
// Closing the popover resets the view; every change was already saved as it was made.
document.addEventListener("visibilitychange", () => { if (document.hidden) { state.draft = {}; state.open = {}; state.sheet = null; state.rename = null; render(); } else autoRefresh(); });
// Live numbers (like the web client): while the popover is shown its data reloads every 60 s, and at once when it is
// shown again after that. Not during setup, nor while a sheet, an expanded account, a rename or a focused field is open
// (a reload rebuilds the view); checked every 5 s.
const REFRESH_MS = 60_000;
const busy = () => !!state.sheet || !!state.rename || Object.values(state.open).some(Boolean) || !!document.activeElement?.matches("input, textarea, select");
function autoRefresh() {
  if (document.hidden || !loadedAt || !state.status || state.status.setup || Date.now() - loadedAt < REFRESH_MS || busy()) return;
  load();
}
setInterval(autoRefresh, 5_000);

on("kc://status", applyStatus);
on("kc://refresh", load);
on("kc://placed", placed);
on("kc://login-url", (url) => { const s = state.sheet; if (s?.type === "connect" && s.phase === "browser") { s.authUrl = url; render(); } });
on("kc://go", (s) => { if (actions.go(s) !== undefined) return; render(); });
on("kc://event", async (ev) => {
  if (ev.type === "gift.ended") {
    const g = state.gifts.received.find((x) => x.gift_id === ev.data.gift_id);
    if (g) { await load(); return toast(`${first(g.giver.name)}'s gift on ${named(g.account_label, g.provider_name)} ended. It left your queue.`); }
  }
  load();
});

[mqLight, mqMore].forEach((m) => m.addEventListener("change", () => { if (state.theme === "system") render(); }));
Promise.all(["icons", "providers"].map((f) => fetch(`vendor/${f}.svg`).then((r) => r.text()))).then(async (svg) => {
  const d = document.createElement("div"); d.hidden = true; d.innerHTML = svg.join(""); document.body.prepend(d);
  const s = await call("status");
  if (s.theme && s.theme !== "system" && !localStorage.getItem("kc-app-theme-pref")) state.theme = s.theme;
  state.status = s;
  state.addr ??= s.typed || undefined; // typed before the app was quit, the first sign-in not finished
  placed(s.placed);
  if (s.setup) { state.screen = "setup"; state.step = s.server && !s.pending_link ? 1 : 0; render(); } else await load();
});
