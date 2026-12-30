// KeyConnect web client: history router, app state, shell, event delegation (ported from mockups/web/js/app.js).
// Every page needs a session: GET /api/web/me first; a 401 sends the browser to Keycloak (client.signIn).
import { html, toString } from "./lib/html.js";
import { count } from "./lib/format.js";
import { applyStyles } from "./lib/dom.js";
import { morphChildren } from "./lib/morph.js";
import { keepFocus, rememberOpener, returnFocus, trapTab } from "./lib/dialog-focus.js";
import { placeMetrics } from "./lib/metrics-island.js";
import { placeTables } from "./lib/tables.js";
import { icon, button, avatar, errorState, modal, table, emptyState, alert } from "./components/ui.js";
import { api, setCsrf, browser } from "./api/client.js";
import * as metrics from "./views/metrics.js";
import * as download from "./views/download.js";
import * as apiAccess from "./views/api.js";
import * as device from "./views/device.js";
import * as group from "./views/group.js";
import * as join from "./views/join.js";

/* Theme preference: "system" (default) follows the OS light/dark setting (and "more contrast" → high contrast). */
const mqLight = matchMedia("(prefers-color-scheme: light)"), mqMore = matchMedia("(prefers-contrast: more)");
export const resolveTheme = (pref) => (pref === "system" ? (mqMore.matches ? "contrast" : mqLight.matches ? "light" : "dark") : pref);

export const state = {
  theme: localStorage.getItem("kc-theme-pref") || "system",
  me: null, page: { status: "loading" }, range: "24h", nav: "closed", overlay: null, toasts: [], ui: {},
};

// Built on first use: views import app.js too, so their exports are not ready while this module evaluates.
let ROUTES = null;
// `live`: the page shows numbers that change on their own, so it refreshes itself (see "Auto refresh" below).
const routes = () => (ROUTES ??= {
  "/download": { view: download.view, load: download.load, title: "Desktop app" },
  "/api-access": { view: apiAccess.view, load: apiAccess.load, title: "API access", live: true },
  "/device": { view: device.view, load: device.load, title: "Approve a sign-in" }, // tool sign-in (no nav entry)
  "/metrics": { ...metrics.page("usage"), title: "Usage", section: "Metrics", live: true },
  "/metrics/performance": { ...metrics.page("performance"), title: "Performance", section: "Metrics", live: true },
  "/metrics/accounts": { ...metrics.page("accounts"), title: "Accounts", section: "Metrics", live: true },
  "/metrics/people": { ...metrics.page("people"), title: "People", section: "Metrics", live: true },
  // My group: group admins only (others get "Page not found")
  "/group/members": { view: group.membersView, load: group.loadMembers, title: "Members", section: "My group", groupAdmin: true },
  "/group/accounts": { view: group.accountsView, load: group.loadAccounts, title: "Accounts", section: "My group", groupAdmin: true },
  "/group/sharing": { view: group.sharingView, load: group.loadOrder, title: "Sharing rules", section: "My group", groupAdmin: true },
  "/group/audit": { view: group.auditView, load: group.loadAudit, title: "Activity", section: "My group", groupAdmin: true },
});
const REDIRECTS = { "/": "/metrics", "/api": "/api-access", "/metrics/cost": "/metrics", "/metrics/overview": "/metrics", "/metrics/reliability": "/metrics/performance", "/group/order": "/group/sharing" }; // `/api`: old mockup path (the server also answers 301)
const NOT_FOUND = {
  title: "Not found",
  view: () => html`<div class="empty"><h3>Page not found</h3><p>This address does not exist.</p><a class="btn" href="/metrics">Go to Usage</a></div>`,
};

const NAV_USER = [
  ["/metrics", "Usage", "chart-bar"], ["/metrics/performance", "Performance", "bolt"], ["/metrics/accounts", "Accounts", "gauge"], ["/metrics/people", "People", "users"],
];

const NAV_GROUP = [["/group/members", "Members", "users-group"], ["/group/accounts", "Accounts", "plug"], ["/group/sharing", "Sharing rules", "arrows-exchange"]];

export const path = () => location.pathname.replace(/\/+$/, "") || "/";
const route = () => { const r = routes()[path()]; return r && (!r.groupAdmin || !state.me || state.me.is_group_admin) ? r : NOT_FOUND; };

function shell(meta, body) {
  const current = path();
  const me = state.me;
  const navLink = ([href, label, ic]) => {
    const active = href === current;
    const asks = href === "/download" && me.open_asks ? me.open_asks : null; // open asks are answered in the desktop app (web shows the count only)
    return html`<a class="nav-link" href="${href}" ${active ? html`aria-current="page"` : ""}>${icon(ic)}<span>${label}</span>${asks ? html`<span class="count badge badge-accent" title="${count(asks, "open ask")}. Answer in the desktop app">${asks}<span class="sr-only"> open ${asks === 1 ? "ask" : "asks"}</span></span>` : ""}</a>`;
  };
  const crumbs = html`${meta.section ? html`<span>${meta.section}</span>${icon("chevron-right", "icon-sm")}` : ""}<strong>${meta.title}</strong>`;
  return html`<a class="skip-link" href="#main">Skip to content</a>
  <div class="shell" data-nav="${state.nav}">
    ${state.nav === "open" ? html`<div class="overlay" data-action="toggle-nav"></div>` : ""}
    <nav class="sidebar" aria-label="Main">
      <a class="brand" href="/metrics"><span class="brand-mark">${icon("key", "icon-sm")}</span>KeyConnect</a>
      ${navLink(["/api-access", "API access", "key"])}${navLink(["/download", "Desktop app", "device-desktop"])}
      <div class="nav-section">Metrics</div>${NAV_USER.map(navLink)}
      ${me.is_group_admin ? html`<div class="nav-section">My group · ${me.group?.name || ""}</div>${NAV_GROUP.map(navLink)}` : ""}
      ${me.litellm_admin_url ? html`<div class="nav-section">Admin</div>
      <a class="nav-link" href="${me.litellm_admin_url}" target="_blank" rel="noopener noreferrer">${icon("shield-lock")}<span>LiteLLM admin</span>${icon("external-link", "icon-sm faint")}</a>` : ""}
      <div class="sidebar-foot stack gap-2">
        <div class="row p-2">${avatar(me.name)}<div class="grow text-sm"><div>${me.name}</div>
          <div class="faint text-xs">${me.is_admin ? "Administrator" : me.is_group_admin ? "Group admin" : "Member"}</div></div>
          ${button({ icon: "logout", variant: "ghost", size: "sm", title: "Sign out", action: "sign-out" })}</div>
        ${button({ label: "Signed-in devices", icon: "device-desktop", variant: "ghost", size: "sm", action: "devices" })}
        ${button({ label: "Add a passkey", icon: "key", variant: "ghost", size: "sm", href: `/api/web/auth/passkey?return_to=${encodeURIComponent(current)}` })}
      </div>
    </nav>
    <div class="main" ${state.nav === "open" ? "inert" : ""}>
      <header class="topbar">
        <button type="button" class="btn btn-ghost btn-icon menu-btn" data-action="toggle-nav" aria-label="Open navigation">${icon("menu-2")}</button>
        <div class="crumbs">${crumbs}</div>
        <div class="demo-bar">${themeButton()}</div>
      </header>
      <main id="main" class="content" tabindex="-1" aria-busy="${String(!!state.page.busy)}">${body}</main>
    </div>
  </div>`;
}

const THEME_ORDER = ["system", "light", "dark", "contrast"];
const THEME_NAME = { system: "System", light: "Light", dark: "Dark", contrast: "High contrast" };
const THEME_ICON = { system: "device-desktop", light: "sun", dark: "moon", contrast: "palette" };
/** One button cycles System → Light → Dark → High contrast. Its label says the current and the next theme. */
export function themeButton() {
  const next = THEME_ORDER[(THEME_ORDER.indexOf(state.theme) + 1) % THEME_ORDER.length];
  const now = state.theme === "system" ? `System (${THEME_NAME[resolveTheme("system")].toLowerCase()})` : THEME_NAME[state.theme];
  return button({ icon: THEME_ICON[state.theme], variant: "ghost", title: `Theme: ${now}. Switch to ${THEME_NAME[next].toLowerCase()}`, action: "cycle-theme" });
}
[mqLight, mqMore].forEach((m) => m.addEventListener("change", () => { if (state.theme === "system") render(); }));

const firstField = (root) => root.querySelector("input, select, button:not([data-action='close-overlay'])") || root.querySelector("button");
let shownOverlay = null;
export function render() {
  document.documentElement.dataset.theme = resolveTheme(state.theme);
  const root = document.getElementById("app");
  if (!state.me) { root.innerHTML = ""; return; } // nothing before the session is known
  const r = route();
  document.title = `${r.title} · KeyConnect`;
  keepFocus(root, () => {
    root.innerHTML = toString(shell(r, r.view({ state, page: state.page })));
    placeMetrics(metrics.parts());
    placeTables();
  });
  const overlayRoot = document.getElementById("overlay-root");
  if (state.overlay && state.overlay === shownOverlay) overlayRoot.classList.add("no-anim"); // the same dialog: no replay
  shownOverlay = state.overlay;
  overlayRoot.innerHTML = state.overlay ? toString(state.overlay()) : "";
  placeTables();
  renderToasts();
  applyStyles(document.body);
  if (state.overlay) firstField(overlayRoot)?.focus();
}

/** Quiet redraw of the page (auto refresh): the live DOM is patched to the new render, so nodes, focus and
 * scroll stay. Dialogs and toasts are not touched. */
export function patch() {
  const root = document.getElementById("app");
  if (!state.me || !root.firstElementChild) { render(); return; }
  const r = route();
  const tpl = document.createElement("template");
  tpl.innerHTML = toString(shell(r, r.view({ state, page: state.page })));
  morphChildren(root, tpl.content);
  placeMetrics(metrics.parts());
  placeTables();
  applyStyles(document.body);
}

/** A whole-page notice instead of any data (no home group, suspended: keyconnect-owns-membership). */
function notice(ic, title, body, action) {
  document.getElementById("app").innerHTML = toString(html`<main class="main"><div class="content">${emptyState({ icon: ic, title, body, action })}</div></main>`);
}

/** The browser's session is another person's now (someone signed in in another tab): this page stops, says so and asks.
 * It keeps its own CSRF token, which that session refuses, so nothing done here ever counts as theirs. */
function someoneElse(me) {
  if (!state.me || state.me.user_id === me.user_id) return false;
  seq += 1; clearTimeout(timer); timer = null; dueAt = 0;
  state.overlay = null; document.getElementById("overlay-root").innerHTML = "";
  notice("users", `${me.name} is signed in now`, `This page was open for ${state.me.name}.`,
    button({ label: `Continue as ${me.name.split(" ")[0]}`, variant: "primary", action: "reload" }));
  return true;
}

let seq = 0, ctrl = null;
/** (Re)loads the current page: the user (open asks count on every page load) and the page's data. Late answers are dropped. */
let loaded = null;
export async function load() {
  const r = route();
  loaded = path();
  ctrl?.abort(); quiet?.abort();
  ctrl = new AbortController();
  const my = ++seq;
  state.page = { status: "loading" };
  render();
  const [me, data] = await Promise.allSettled([api.me(), r.load ? r.load(ctrl.signal) : Promise.resolve(null)]);
  if (my !== seq) return;
  if (me.status === "rejected") {
    if (me.reason.status === 401) return; // on its way to Keycloak
    if (me.reason.code === "keyconnect_suspended") { notice("lock", "Your access is suspended"); return; }
  } else {
    if (someoneElse(me.value)) return;
    state.me = me.value;
    setCsrf(me.value.csrf_token);
  }
  if (!state.me) { document.getElementById("app").innerHTML = toString(errorState({})); return; }
  if (!state.me.group && !state.me.is_admin) { // membership "No group, no data": nothing to show without a home group
    notice("users", "You need an invite to join KeyConnect", "Ask a group admin for an invite link.");
    return;
  }
  if (data.status === "rejected" && data.reason.status === 401) return;
  state.page = data.status === "fulfilled" ? { status: "ok", data: data.value, updatedAt: Date.now() } : { status: "error", error: data.reason };
  render();
  failures = 0;
  schedule(REFRESH_MS);
}

/** Another time range, scope or group on the same page: what is shown stays, dimmed only when the answer takes a moment,
 * and changes in place once the new numbers are in (no skeleton; sorting, filters and scroll stay). */
export async function swap() {
  if (state.page.status !== "ok") return load();
  ctrl?.abort(); quiet?.abort(); ctrl = new AbortController();
  const my = ++seq;
  state.page = { ...state.page, busy: true };
  patch();
  let page;
  try { page = { status: "ok", data: await route().load(ctrl.signal), updatedAt: Date.now() }; } catch (e) { if (e?.status === 401) return; page = { status: "error", error: e }; }
  if (my !== seq) return;
  state.page = page; failures = 0;
  patch();
  schedule(REFRESH_MS);
}

/* Auto refresh: a `live` page refreshes itself every 60 s while the tab is visible, quietly (no skeleton; `patch`).
 * Hidden tab: paused; shown again: refreshed at once when due. Not while a dialog is open or a field has focus
 * (checked again every 5 s). A failed refresh keeps the data, shows "Couldn't refresh" next to "Updated" and
 * retries after 2, 4, 8 minutes (at most 10); no toast. */
export const REFRESH_MS = 60_000;
const BUSY_RETRY_MS = 5_000, BACKOFF_MAX_MS = 600_000;
let timer = null, dueAt = 0, failures = 0, quiet = null;

function schedule(ms) {
  clearTimeout(timer); timer = null;
  dueAt = Date.now() + ms;
  if (!document.hidden) timer = setTimeout(tick, ms);
}
const busy = () => !!state.overlay || !!document.activeElement?.matches("input, textarea, select, [contenteditable]");
function tick() {
  timer = null;
  if (!route().live || state.page.status === "loading") return; // the next load() schedules again
  if (busy()) { schedule(BUSY_RETRY_MS); return; }
  refresh();
}

/** One quiet refresh of the current page (also the ↻ button once the page has data). A navigation drops it. */
export async function refresh() {
  const r = route(), my = seq;
  quiet?.abort();
  quiet = new AbortController();
  const [me, data] = await Promise.allSettled([api.me(), r.load(quiet.signal)]);
  if (my !== seq) return;
  if (me.status === "fulfilled" && someoneElse(me.value)) return;
  if (me.status === "fulfilled") { state.me = me.value; setCsrf(me.value.csrf_token); }
  if (data.status === "fulfilled") {
    failures = 0;
    state.page = { status: "ok", data: data.value, updatedAt: Date.now() };
  } else {
    if (data.reason?.status === 401 || data.reason?.name === "AbortError") return;
    failures += 1;
    state.page = { ...state.page, refreshFailed: true };
  }
  patch();
  schedule(failures ? Math.min(REFRESH_MS * 2 ** failures, BACKOFF_MAX_MS) : REFRESH_MS);
}

document.addEventListener("visibilitychange", () => {
  clearTimeout(timer); timer = null;
  if (document.hidden || !dueAt) return;
  timer = setTimeout(tick, Math.max(0, dueAt - Date.now()));
});

export function navigate(to, { replace = false } = {}) {
  history[replace ? "replaceState" : "pushState"](null, "", to);
  state.nav = "closed"; state.overlay = null;
  start();
  window.scrollTo(0, 0);
}

function start() {
  if (join.isJoin(path())) return join.start(); // public: renders without the shell and without a sign-in redirect
  const to = REDIRECTS[path()];
  if (to) { history.replaceState(null, "", to + location.search); }
  return load();
}

let onClose = null;
export const openOverlay = (fn, closed = null) => { if (!state.overlay) rememberOpener(); document.getElementById("overlay-root")?.classList.remove("no-anim"); state.overlay = fn; onClose = closed; render(); };
export const closeOverlay = () => { state.overlay = null; const fn = onClose; onClose = null; document.getElementById("overlay-root")?.classList.remove("no-anim"); render(); returnFocus(); fn?.(); };
/** Redraws only the open dialog, in place: no open animation, scroll and focus kept (a dialog changing step). */
export function refreshOverlay(fn) {
  const root = document.getElementById("overlay-root");
  const top = root.querySelector(".drawer-body, .modal-body")?.scrollTop || 0;
  const focused = root.contains(document.activeElement) ? document.activeElement : null;
  const key = focused ? `${focused.id}|${focused.dataset.action || ""}|${focused.dataset.change || ""}` : "";
  state.overlay = fn; root.classList.add("no-anim"); root.innerHTML = toString(fn()); placeTables(); applyStyles(root);
  const body = root.querySelector(".drawer-body, .modal-body"); if (body) body.scrollTop = top;
  const again = key && [...root.querySelectorAll("button, select, input")].find((e) => `${e.id}|${e.dataset.action || ""}|${e.dataset.change || ""}` === key);
  (again || firstField(root))?.focus();
}
/** Toasts redraw only #toast-root: a full render() would rebuild the page (flicker, focus and scroll lost). */
function renderToasts() {
  document.getElementById("toast-root").innerHTML = toString(html`${state.toasts.map((t) => html`<div class="toast" role="status">${icon(t.icon || "circle-check")}<div class="grow"><strong>${t.title}</strong>${t.body ? html`<div class="muted">${t.body}</div>` : ""}</div></div>`)}`);
}
export const toast = (title, body, ic) => {
  const t = { title, body, icon: ic }; state.toasts.push(t); renderToasts();
  setTimeout(() => { state.toasts = state.toasts.filter((x) => x !== t); renderToasts(); }, 5000);
};

/** Copy feedback in place (components/ui.js copyButton): only this button flips to "Copied" for 1.5 s. */
const COPIED_MS = 1500;
const copy = async (el) => {
  try {
    if (!navigator.clipboard) throw new Error("no clipboard");
    await navigator.clipboard.writeText(el.dataset.copy);
  } catch {
    toast("Could not copy", "Select the text and copy it yourself.", "alert-triangle"); return;
  }
  const label = el.dataset.label ?? (el.dataset.label = el.getAttribute("aria-label") || "Copy");
  clearTimeout(el.copiedTimer);
  el.setAttribute("data-copied", ""); el.setAttribute("aria-label", "Copied"); el.title = "Copied";
  el.copiedTimer = setTimeout(() => { el.removeAttribute("data-copied"); el.setAttribute("aria-label", label); el.title = label; }, COPIED_MS);
};

/** Account menu: desktop app sessions (Keycloak offline sessions of the desktop client): label and last use only. */
export const ago = (iso) => {
  const m = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 60000));
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${count(Math.round(m / 1440), "day")} ago`;
};
const devicesModal = () => modal({ title: "Signed-in devices", wide: true, body: html`<div class="stack">
  <p class="muted text-sm">Desktop apps signed in to your account. Revoke one you don't recognise or no longer use; it must sign in again.</p>
  ${state.ui.devices === undefined ? html`<div class="skeleton sk-line w-40"></div>` : state.ui.devices === null ? errorState({ retry: "devices" }) : table({ caption: "Signed-in devices", columns: [
    { label: "Device", render: (d) => html`<span>${d.label}</span>` },
    { label: "Last active", filter: "date", value: (d) => Date.parse(d.last_seen_at), render: (d) => ago(d.last_seen_at) },
    { label: "", align: "right", render: (d) => button({ label: "Revoke", size: "sm", variant: "ghost-danger", action: "device-revoke", attrs: `data-id="${d.id}"` }) },
  ], rows: state.ui.devices, empty: emptyState({ icon: "device-desktop", title: "No signed-in devices", body: "Sign in from the desktop app to see it here.", action: html`<a class="btn" href="/download">Get the desktop app</a>` }) })}</div>` });

const ACTIONS = {
  devices: async () => {
    state.ui.devices = undefined; openOverlay(devicesModal);
    try { state.ui.devices = await api.devices(); } catch { state.ui.devices = null; }
    if (state.overlay === devicesModal) render();
  },
  "device-revoke": async (el) => {
    const d = state.ui.devices.find((x) => x.id === el.dataset.id);
    try { await api.revokeDevice(d.id); } catch { toast("Could not revoke the device", "Nothing was changed. Try again.", "alert-triangle"); return; }
    state.ui.devices = state.ui.devices.filter((x) => x !== d); render();
    toast("Device signed out", `${d.label} stops working within 5 minutes and must sign in again.`, "circle-x");
  },
  // the phone menu behaves like a dialog: the focus goes in, and back to the menu button
  "toggle-nav": () => { state.nav = state.nav === "open" ? "closed" : "open"; render(); document.querySelector(state.nav === "open" ? "nav.sidebar a" : ".menu-btn")?.focus(); },
  "cycle-theme": () => { state.theme = THEME_ORDER[(THEME_ORDER.indexOf(state.theme) + 1) % THEME_ORDER.length]; localStorage.setItem("kc-theme-pref", state.theme); render(); },
  // the 2nd click of a double click that opened a dialog lands on its backdrop: keep the dialog open
  "close-overlay": (el, e) => { if (e?.detail > 1 && el.classList.contains("overlay")) return; closeOverlay(); },
  range: (el) => { state.range = el.dataset.value; swap(); },
  refresh: () => (route().live && state.page.status === "ok" ? refresh() : load()),
  retry: () => load(),
  reload: () => browser.go(location.pathname + location.search),
  copy,
  "sign-out": async () => { const r = await api.logout(); browser.go(r.end_session_url); },
};

/** Same-origin page links are handled by the router; API, download and update paths load normally. */
const isPageLink = (a, e) => a && !a.hasAttribute("download") && !a.target && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey && e.button === 0
  && /^\/(?!\/|api\/|downloads\/|updates\/|auth\/)/.test(a.getAttribute("href") || "");

/** Page actions are looked up at call time (the view modules finish loading after this one). */
const action = (name) => ACTIONS[name] || metrics.actions[name] || download.actions[name] || apiAccess.actions[name] || device.actions[name] || group.actions[name] || join.actions[name];

document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-action]");
  if (el) {
    if (el.tagName === "INPUT" && el.type === "checkbox") return; // handled on change
    const fn = action(el.dataset.action);
    if (fn) { e.preventDefault(); fn(el, e); }
    return;
  }
  const a = e.target.closest("a[href]");
  if (isPageLink(a, e)) { e.preventDefault(); navigate(a.getAttribute("href")); }
});
document.addEventListener("keydown", (e) => {
  if (state.overlay) { if (e.key === "Escape") closeOverlay(); else trapTab(e); }
  else if (state.nav === "open") { if (e.key === "Escape") ACTIONS["toggle-nav"](); else trapTab(e, document.querySelector("nav.sidebar")); }
});
matchMedia("(max-width: 900px)").addEventListener("change", () => { if (state.nav === "open") ACTIONS["toggle-nav"](); }); // the menu is a column again
document.addEventListener("submit", (e) => {
  const form = e.target.closest("form[data-form]"); if (!form) return;
  e.preventDefault(); action(form.dataset.form)?.(form, e);
});
document.addEventListener("change", (e) => {
  const el = e.target;
  if (el.id === "m-group") { action("metrics-group")(el); return; }
  const fn = (el.dataset.change && action(el.dataset.change)) || (el.dataset.action && action(el.dataset.action));
  if (fn) fn(el, e);
});
window.addEventListener("popstate", () => { if (path() === loaded) return; state.nav = "closed"; state.overlay = null; start(); }); // same path: in-page #anchor

/** Boot: loads the current page. Returns when the first load settles (tests await it). */
export const boot = () => start();
