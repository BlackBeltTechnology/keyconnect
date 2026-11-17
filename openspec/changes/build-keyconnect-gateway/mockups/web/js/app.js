// KeyConnect web mockup: hash router, app state, shell, event delegation.
import { html, toString } from "./lib/html.js";
import { mountCharts, destroyCharts } from "./lib/charts.js";
import { icon, button, avatar, skeletonPanels, errorState, GATEWAY } from "./components/ui.js";
import { me, events, accounts } from "./data/mock.js";
import * as user from "./views/user.js";
import * as acct from "./views/accounts.js";
import * as metrics from "./views/metrics.js";
import * as welcome from "./views/welcome.js";
import * as admin from "./views/admin.js";
import * as api from "./views/api.js";

/* Theme preference: "system" (default) follows the OS light/dark setting (and "more contrast" → high contrast). */
const mqLight = matchMedia("(prefers-color-scheme: light)"), mqMore = matchMedia("(prefers-contrast: more)");
export const resolveTheme = (pref) => (pref === "system" ? (mqMore.matches ? "contrast" : mqLight.matches ? "light" : "dark") : pref);

export const state = {
  theme: localStorage.getItem("kc-theme-pref") || "system",
  role: localStorage.getItem("kc-role") || "admin",
  demo: "normal", range: "24h", nav: "closed", overlay: null, toasts: [], ui: {},
};

const ROUTES = [
  ["/", null, { redirect: "/metrics" }],
  ["/keycloak", welcome.login, { bare: true, public: true, title: "Sign in" }],
  ["/download", welcome.download, { title: "Desktop app" }],
  ["/api", api.apiAccess, { title: "API access" }],
  ["/metrics", metrics.overview, { title: "Overview", section: "Metrics" }],
  ["/metrics/cost", metrics.cost, { title: "Cost and tokens", section: "Metrics" }],
  ["/metrics/performance", metrics.performance, { title: "Performance", section: "Metrics" }],
  ["/metrics/reliability", metrics.reliability, { title: "Reliability", section: "Metrics" }],
  ["/metrics/accounts", metrics.accountsView, { title: "Accounts", section: "Metrics" }],
  ["/metrics/people", metrics.people, { title: "People", section: "Metrics" }],
  ["/accounts/:id", acct.detail, { title: "Account", admin: true, parent: ["All accounts", "#/admin/accounts"] }],
  ["/admin", admin.overview, { title: "Admin overview", admin: true }],
  ["/admin/users", admin.users, { title: "Groups and users", admin: true }],
  ["/admin/accounts", admin.accountsView, { title: "All accounts", admin: true }],
  ["/admin/policies", admin.policies, { title: "Sharing and limits", admin: true }],
  ["/admin/catalog", admin.catalogView, { title: "Model catalog", admin: true }],
  ["/admin/routing", admin.routingView, { title: "Routing", admin: true }],
  ["/admin/updates", admin.updatesView, { title: "Gateway updates", admin: true }],
  ["/admin/audit", admin.auditView, { title: "Audit log", admin: true }],
  ["/admin/settings", admin.settingsView, { title: "System settings", admin: true }],
];

const NAV_USER = [
  ["/metrics", "Overview", "layout-dashboard"], ["/metrics/cost", "Cost and tokens", "coins"], ["/metrics/performance", "Performance", "bolt"],
  ["/metrics/reliability", "Reliability", "shield-check"], ["/metrics/accounts", "Accounts", "gauge"], ["/metrics/people", "People", "users"],
];
const NAV_ADMIN = [
  ["/admin", "Overview", "gauge"], ["/admin/users", "Groups and users", "users"], ["/admin/accounts", "All accounts", "database"],
  ["/admin/policies", "Sharing and limits", "scale"], ["/admin/catalog", "Model catalog", "layers-intersect"], ["/admin/routing", "Routing", "route"],
  ["/admin/updates", "Gateway updates", "arrow-up-circle"], ["/admin/audit", "Audit log", "history"], ["/admin/settings", "System settings", "settings"],
];

function match(path) {
  for (const [pattern, view, meta] of ROUTES) {
    const keys = [];
    const re = new RegExp("^" + pattern.replace(/:(\w+)/g, (_, k) => (keys.push(k), "([^/]+)")) + "$");
    const m = path.match(re);
    if (m) return { view, meta, params: Object.fromEntries(keys.map((k, i) => [k, m[i + 1]])) };
  }
  return { view: () => html`<div class="empty"><h3>Page not found</h3><p>This address does not exist.</p><a class="btn" href="#/">Go to overview</a></div>`, meta: { title: "Not found" }, params: {} };
}

const path = () => (location.hash.replace(/^#/, "") || "/").split("?")[0];

function shell(meta, body) {
  const current = path();
  const navLink = ([href, label, ic]) => {
    const active = href === current || (href !== "/metrics" && href !== "/admin" && current.startsWith(href + "/"));
    const count = null;
    return html`<a class="nav-link" href="#${href}" ${active ? html`aria-current="page"` : ""}>${icon(ic)}<span>${label}</span>${count ? html`<span class="count badge badge-accent">${count}</span>` : ""}</a>`;
  };
  const crumbs = meta.parent ? html`<a href="${meta.parent[1]}" class="muted">${meta.parent[0]}</a>${icon("chevron-right", "icon-sm")}<strong>${meta.title}</strong>`
    : html`${meta.admin ? html`<span>Admin</span>${icon("chevron-right", "icon-sm")}` : meta.section ? html`<span>${meta.section}</span>${icon("chevron-right", "icon-sm")}` : ""}<strong>${meta.title}</strong>`;
  return html`<a class="skip-link" href="#main">Skip to content</a>
  <div class="shell" data-nav="${state.nav}">
    <nav class="sidebar" aria-label="Main">
      <a class="brand" href="#/"><span class="brand-mark">${icon("key", "icon-sm")}</span>KeyConnect</a>
      ${navLink(["/api", "API access", "key"])}${navLink(["/download", "Desktop app", "device-desktop"])}
      <div class="nav-section">Metrics</div>${NAV_USER.map(navLink)}
      ${state.role === "admin" ? html`<div class="nav-section">Admin</div>${NAV_ADMIN.map(navLink)}` : ""}
      <div class="sidebar-foot stack" style="gap:var(--space-2)">
        <div class="row" style="padding:var(--space-2)">${avatar(me.name)}<div class="grow" style="font-size:var(--text-sm)"><div>${me.name}</div>
          <div class="faint" style="font-size:var(--text-xs)">${state.role === "admin" ? "Administrator" : "Member"} · Keycloak</div></div>
          ${button({ icon: "logout", variant: "ghost", size: "sm", title: "Sign out", action: "sign-out" })}</div>
      </div>
    </nav>
    <div class="main">
      <header class="topbar">
        <button type="button" class="btn btn-ghost btn-icon menu-btn" data-action="toggle-nav" aria-label="Open navigation">${icon("menu-2")}</button>
        <div class="crumbs">${crumbs}</div>
        <div class="demo-bar">
          ${state.role === "admin" ? html`<a class="btn btn-ghost btn-sm" href="${GATEWAY}" target="_blank" rel="noopener">${icon("server", "icon-sm")}<span>Gateway console</span>${icon("external-link", "icon-sm")}<span class="sr-only"> (opens in a new tab)</span></a>` : ""}
          ${themeButton()}
        </div>
      </header>
      <main id="main" class="content" tabindex="-1">${body}</main>
    </div>
  </div>
  ${demoPanel()}`;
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

function demoPanel(front) {
  return html`<div class="mock-panel" aria-label="Mockup controls (not part of the product)"><strong class="faint">Mockup</strong>
    ${front ? html`<span class="faint">Keycloak login theme, not part of the web client</span>` : html`
    <label class="sr-only" for="demo-state">Preview state</label>
    <select id="demo-state" class="select" data-change="demo">${["normal", "loading", "empty", "error"].map((d) => html`<option value="${d}" ${state.demo === d ? "selected" : ""}>${d}</option>`)}</select>
    <label class="sr-only" for="demo-role">Role</label>
    <select id="demo-role" class="select" data-change="role"><option value="admin" ${state.role === "admin" ? "selected" : ""}>admin</option><option value="member" ${state.role === "member" ? "selected" : ""}>member</option></select>`}
  </div>`;
}

function renderBody(m) {
  if (m.meta.admin && state.role !== "admin") return html`<div class="empty">${icon("shield-lock")}<h3>Admins only</h3><p>This page needs the admin role in Keycloak. Your accounts, share requests and grants are in the KeyConnect desktop app.</p><a class="btn" href="#/metrics">Back to metrics</a></div>`;
  if (!m.meta.bare && state.demo === "loading") return skeletonPanels();
  if (!m.meta.bare && state.demo === "error") return errorState({});
  return m.view({ ...m.params, state, empty: state.demo === "empty" });
}

export function render() {
  destroyCharts();
  document.documentElement.dataset.theme = resolveTheme(state.theme);
  const m = match(path());
  if (m.meta.redirect) { location.replace("#" + m.meta.redirect); return; }
  document.title = `${m.meta.title} · KeyConnect`;
  const body = renderBody(m);
  const root = document.getElementById("app");
  root.innerHTML = toString(m.meta.bare ? html`${body}${demoPanel(true)}` : shell(m.meta, body));
  document.getElementById("overlay-root").innerHTML = state.overlay ? toString(state.overlay()) : "";
  document.getElementById("toast-root").innerHTML = toString(html`${state.toasts.map((t) => html`<div class="toast" role="status">${icon(t.icon || "circle-check")}<div class="grow"><strong>${t.title}</strong>${t.body ? html`<div class="muted">${t.body}</div>` : ""}</div></div>`)}`);
  requestAnimationFrame(mountCharts);
  if (state.overlay) document.querySelector(".modal, .drawer")?.querySelector("input, select, button:not([data-action='close-overlay'])")?.focus();
}

export const openOverlay = (fn) => { state.overlay = fn; render(); };
export const closeOverlay = () => { state.overlay = null; render(); };
export const toast = (title, body, ic) => {
  const t = { title, body, icon: ic }; state.toasts.push(t); render();
  setTimeout(() => { state.toasts = state.toasts.filter((x) => x !== t); render(); }, 5000);
};

const ACTIONS = {
  "toggle-nav": () => { state.nav = state.nav === "open" ? "closed" : "open"; render(); },
  "cycle-theme": () => { state.theme = THEME_ORDER[(THEME_ORDER.indexOf(state.theme) + 1) % THEME_ORDER.length]; localStorage.setItem("kc-theme-pref", state.theme); render(); },
  "close-overlay": closeOverlay,
  range: (el) => { state.range = el.dataset.value; render(); },
  copy: (el) => { navigator.clipboard?.writeText(el.dataset.copy); toast("Copied to clipboard"); },
  retry: () => { state.demo = "normal"; render(); },
  ui: (el) => { state.ui[el.dataset.key] = el.dataset.value; render(); },
  ...user.actions, ...acct.actions, ...admin.actions, ...metrics.actions, ...welcome.actions, ...api.actions,
  "sign-out": () => { location.hash = "#/keycloak"; }, // production: RP-initiated logout, then Keycloak's login page
};

document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-action]");
  if (el) {
    if (el.tagName === "INPUT" && el.type === "checkbox") return; // handled on change
    const fn = ACTIONS[el.dataset.action];
    if (fn) { e.preventDefault(); fn(el, e); }
    return;
  }
  const row = e.target.closest("tr[data-href]");
  if (row) location.hash = row.dataset.href;
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && state.overlay) closeOverlay();
  if (e.key === "Enter" && e.target.matches("tr[data-href]")) location.hash = e.target.dataset.href;
});
document.addEventListener("submit", (e) => {
  const form = e.target.closest("form[data-form]"); if (!form) return;
  e.preventDefault(); welcome.submitLogin(form);
});
document.addEventListener("change", (e) => {
  const el = e.target;
  if (el.dataset.change === "demo") { state.demo = el.value; render(); return; }
  if (el.id === "m-group") { state.ui.metricsGroup = el.value; render(); return; }
  if (el.dataset.change === "role") { state.role = el.value; localStorage.setItem("kc-role", el.value); render(); return; }
  const fn = el.dataset.action && ACTIONS[el.dataset.action];
  if (fn) fn(el, e);
});
document.addEventListener("input", (e) => { const fn = e.target.dataset.input && ACTIONS[e.target.dataset.input]; if (fn) fn(e.target, e); });
window.addEventListener("hashchange", () => { state.nav = "closed"; state.overlay = null; render(); window.scrollTo(0, 0); });
let rz; window.addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(render, 200); });

fetch("vendor/icons.svg").then((r) => r.text()).then((svg) => {
  document.getElementById("sprite").innerHTML = svg;
  render();
});
