// Metrics: four tabs over the KPI API (/api/web/kpi/*). Members see themselves or their own group; admins can also
// see all groups. Every tab shares one header (scope, Models and People filters, time range, Refresh). Ported from mockups/web/js/views/metrics.js.
import { html } from "../lib/html.js";
import * as f from "../lib/format.js";
import { asksNote, button, panel, table, segmented, select, pageHead, timeRange, emptyState, errorState, skeletonPanels, avatar, status, updatedNote, providerMark } from "../components/ui.js";
import { api } from "../api/client.js";
import { state, swap } from "../app.js";
import { splitBar } from "./accounts.js";

/** What the address asks for, read once: scope, group, time range, models and people. From then on the state leads and the
 * address follows it (`showInAddress`), so a copied link, a reload and the next metrics page show the same. */
const FILTERS = ["models", "people"];
function asked() {
  if (state.ui.metricsPick) return state.ui;
  const q = new URLSearchParams(location.search);
  if (["1h", "7d", "30d"].includes(q.get("range"))) state.range = q.get("range");
  return Object.assign(state.ui, { metricsScope: ["group", "all"].includes(q.get("scope")) ? q.get("scope") : "me", metricsGroup: q.get("group") || "all",
    metricsPick: Object.fromEntries(FILTERS.map((k) => [k, q.get(k)?.split(",").filter(Boolean) || []])) });
}
/** Effective scope. Members can never leave their own group; "all" is admin-only. */
export const scopeOf = () => {
  const s = asked().metricsScope;
  return s === "all" && state.me && !state.me.is_admin ? "group" : s;
};
const groupName = () => state.me.group?.name;
/** The chosen group of "All groups"; a group that is gone counts as all of them. */
const groupFilter = () => { const id = asked().metricsGroup; return !state.me || (state.me.groups || []).some((g) => g.id === id) ? id : "all"; };
const groupLabel = (id) => (state.me.groups || []).find((g) => g.id === id)?.name || id;
const who = () => ({ me: "your", group: `${groupName() || "your group"}'s`, all: groupFilter() === "all" ? "every group's" : `${groupLabel(groupFilter())}'s` }[scopeOf()]);

/** People compares members, so there it is never "me". */
export const query = (tab) => {
  const scope = tab === "people" && scopeOf() === "me" ? "group" : scopeOf();
  return { scope, range: state.range, group_id: scope === "all" && groupFilter() !== "all" ? groupFilter() : null };
};

const picked = () => asked().metricsPick;
const byPerson = (tab) => query(tab).scope !== "me";
const isPicked = (tab) => picked().models.length > 0 || (byPerson(tab) && picked().people.length > 0);
const showInAddress = () => {
  if (!location.pathname.startsWith("/metrics")) return; // left meanwhile
  const u = new URL(location.href), scope = scopeOf(), group = groupFilter();
  const now = { scope: scope !== "me" && scope, group: scope === "all" && group !== "all" && group, range: state.range !== "24h" && state.range, models: picked().models.join(","), people: picked().people.join(",") };
  for (const [k, v] of Object.entries(now)) if (v) u.searchParams.set(k, v); else u.searchParams.delete(k);
  history.replaceState(null, "", u.pathname + u.search.replaceAll("%2C", ",").replaceAll("%2F", "/") + u.hash);
};
const pick = (change) => { Object.assign(picked(), change); showInAddress(); swap(); };
const filtered = (tab) => ({ ...query(tab), models: picked().models.join(",") || null, people: (byPerson(tab) && picked().people.join(",")) || null });

/** Props of the React parts (lib/metrics-island.js) for what is on the page now. */
export const parts = () => ({
  filters: { options: state.page.data?.filters, picked: picked(), onPick: pick, people: !!state.me && byPerson(location.pathname.endsWith("/people") ? "people" : "") },
  [state.page.data?.totals ? "usage" : "performance"]: { data: state.page.data, range: state.range, models: picked().models, onModels: (models) => pick({ models }),
    onToggle: (m) => { const now = picked().models; pick({ models: now.includes(m) ? now.filter((x) => x !== m) : [...now, m] }); } },
});

/** Route entry for one tab: view + loader. Performance also reads model insight; People needs a group scope. */
export const page = (tab) => ({
  view: (ctx) => { asked(); return VIEWS[tab](ctx); },
  load: async (signal) => {
    const data = await read(tab, signal), known = new Set(data.filters?.people.map((p) => p.user_id));
    // a link from someone who sees more people: who can't be chosen here is dropped, not "Nothing matches"
    if (!data.filters || !byPerson(tab) || picked().people.every((id) => known.has(id))) return data;
    picked().people = picked().people.filter((id) => known.has(id));
    return read(tab, signal);
  },
});
async function read(tab, signal) {
  // the first load runs beside /me: ask who this is before asking for every group's numbers
  if (scopeOf() === "all" && !state.me) {
    const me = await api.me();
    if (!me.is_admin) state.ui.metricsScope = "group";
    if (!(me.groups || []).some((g) => g.id === state.ui.metricsGroup)) state.ui.metricsGroup = "all";
  }
  showInAddress();
  const q = filtered(tab), choices = api.kpi("filters", query(tab), signal).catch(() => null); // without them the page still works
  if (tab !== "performance") { const [d, filters] = await Promise.all([api.kpi(tab, q, signal), choices]); return { ...d, filters }; }
  const [speed, errors, insight, filters] = await Promise.all([api.kpi("performance", q, signal), api.kpi("reliability", q, signal), api.modelInsight(signal).catch(() => null), choices]);
  return { ...errors, ...speed, insight, filters };
}

function head(title, desc, tab) {
  const { scope: s } = query(tab), me = state.me;
  const scopes = [...(tab === "people" ? [] : [{ id: "me", label: "Me" }]), { id: "group", label: groupName() ? `My group (${groupName()})` : "My group" }, ...(me.is_admin ? [{ id: "all", label: "All groups" }] : [])];
  return html`${pageHead({ title, desc, actions: html`${timeRange(state.range)}${updatedNote(state.page)}${button({ icon: "refresh", variant: "ghost", title: "Refresh", action: "refresh" })}` })}
    <div class="row wrap mb-4 gap-3">
      ${scopes.length < 2 ? "" : segmented(scopes, s, "metrics-scope", "Whose usage")}
      ${s === "all" ? html`<div class="w-group">${select({ id: "m-group", label: "Group", options: [["all", "All groups"], ...(me.groups || []).map((g) => [g.id, g.name])], value: groupFilter() })}</div>` : ""}
      <div data-island="filters"></div>
      ${scopes.length < 2 ? "" : html`<span class="grow"></span><span class="faint text-xs">${me.is_admin ? "Admins can see every group." : `You can see only ${groupName()}.`}</span>`}
    </div>`;
}
const empty = () => panel({ body: emptyState({ icon: "chart-line", title: "No requests in this time range", body: "Send a request through KeyConnect from any tool, or pick a longer time range.", action: button({ label: "Show last 30 days", action: "range", attrs: 'data-value="30d"' }) }) });
const noMatch = () => panel({ body: emptyState({ icon: "filter", title: "Nothing matches these filters", body: "Choose other models or people, or a longer time range.", action: button({ label: "Clear filters", action: "metrics-clear" }) }) });
const noGroup = () => panel({ body: emptyState({ icon: "users", title: "You have no group", body: "Choose All groups to see every group, or join a group on the People page of the admin site." }) });
const noMembers = () => panel({ body: emptyState({ icon: "users", title: "No one in this group yet", body: "People join with an invite link." }) });
const manyGroups = () => panel({ body: emptyState({ icon: "users", title: "You need an invite to join KeyConnect", body: "Ask a group admin for an invite link. You can still choose All groups." }) });

/** Shared loading, error, "no group" and empty handling; `isEmpty(data)` decides the empty state (`emptyView`, default "No requests"). */
const tabView = (title, desc, isEmpty, body, emptyView = empty, tab) => ({ page }) => {
  const h = head(title, typeof desc === "function" ? desc() : desc, tab);
  if (page.status === "loading") return html`${h}${skeletonPanels()}`;
  if (page.status === "error") return html`${h}${page.error?.code === "keyconnect_group_required" ? manyGroups() : panel({ body: errorState({}) })}`;
  const d = page.data;
  if (d?.meta?.no_group) return html`${h}${noGroup()}`;
  if (d && isEmpty(d)) return html`${h}${isPicked(tab) ? noMatch() : emptyView()}`;
  return html`${h}${body(d)}`;
};

const dash = "-";
const num = (v, fmt) => (v == null ? dash : fmt(v));
/* ---------------- usage (React: metrics/usage.jsx) ---------------- */
const usage = tabView("Usage", () => `What ${who()} requests used, at list price.`, (d) => !d.totals.requests, () => html`<div data-island="usage"></div>`);

/* ---------------- performance (React: metrics/performance.jsx) ---------------- */
const performance = tabView("Performance", () => `How fast and how reliably ${who()} requests were answered.`, (d) => !d.models.length && d.success_rate == null && !d.errors, () => html`<div data-island="performance"></div>`);

/* ---------------- accounts (quota) ---------------- */
const accountsView = tabView("Accounts", () => `Quota use on ${who()} accounts: who used each window and how much is left.`, (d) => !d.accounts.length, (d) => html`<div class="stack">${asksNote(state.me.open_asks)}${panel({ flush: true, body: table({ caption: "Quota by account", columns: [
    { label: "Account", render: (a) => html`<div class="row">${providerMark(a.provider, a.provider_name)}<div class="cell-main"><span>${a.label}</span><small>${[a.provider_name, a.owner?.name ?? (a.shared_all ? "shared with all groups" : "group account")].filter(Boolean).join(" · ")}</small></div></div>` },
    { label: "Usage", render: (a) => html`<div class="stack gap-3 min-w-bar">${a.windows.length ? a.windows.map((w) => splitBar(a, w, { compact: true, meId: state.me.user_id }))
      : html`<span class="muted text-sm">${a.spend_7d_usd == null ? dash : `${f.usd(a.spend_7d_usd)}${a.weekly_budget_usd == null ? "" : ` of ${f.usd(a.weekly_budget_usd)}`} this week`}</span>`}</div>` },
    { label: "Value this month", align: "right", value: (a) => a.value_this_month_usd, render: (a) => html`<span class="num">${f.usd(a.value_this_month_usd)}</span>${a.fee_usd == null ? "" : html`<div class="faint text-xs">for ${f.usd(a.fee_usd)} fee</div>`}` },
    { label: "Status", filter: "choice", render: (a) => status(a.status) }], rows: d.accounts }) })}</div>`);

/* ---------------- people ---------------- */
const people = ({ page }) => {
  // Every member is listed; one without requests says so under the name, with dashes instead of a row of zeros.
  const used = (label, key, fmt) => ({ label, align: "right", value: (u) => (u.requests ? u[key] : null), render: (u) => (u.requests && u[key] != null ? html`<span class="num">${fmt(u[key])}</span>` : html`<span class="faint">${dash}</span>`) });
  const note = (u) => (u.signed_in === false ? "Not signed in yet" : u.requests ? "" : "No requests in this range");
  return tabView("People", () => scopeOf() === "all" && groupFilter() === "all" ? "Usage per person in every group." : `Usage per person in ${scopeOf() === "all" ? groupLabel(groupFilter()) : groupName()}.`, (d) => !d.people.length, (d) => panel({ flush: true, body: table({ caption: "Usage by person", columns: [
    { label: "Person", render: (u) => html`<div class="row">${avatar(u.person.name, true)}<div class="cell-main"><span>${u.person.name}${u.person.user_id === state.me.user_id ? " (you)" : ""}</span>${note(u) ? html`<small>${note(u)}</small>` : ""}</div></div>` },
    used("Requests", "requests", f.int), used("Tokens", "tokens", f.tokens), used("Cost", "cost_usd", f.usd),
    { label: "Own accounts", align: "right", value: (u) => u.own_accounts, render: (u) => html`<span class="num">${u.own_accounts}</span>` },
    used("From others", "used_from_others_pct", (v) => f.pct(v, 0))],
    rows: d.people }) }), noMembers, "people")({ page });
};

const VIEWS = { usage, performance, accounts: accountsView, people };

export const actions = {
  "metrics-scope": (el) => { state.ui.metricsScope = el.dataset.value; pick({ people: [] }); },
  "metrics-group": (el) => { state.ui.metricsGroup = el.value; pick({ people: [] }); }, // other people
  "metrics-clear": () => pick({ models: [], people: [] }),
};
