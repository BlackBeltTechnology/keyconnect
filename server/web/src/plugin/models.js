// Models page (design D28, user review on staging): one collapsible section per model maker, Search and filters for
// hundreds of models, dated snapshots folded under their alias, short names and the price source above the list, a
// model drawer with LiteLLM's data, and connection settings per model and per route (write-only header values).
import { html } from "../lib/html.js";
import { count } from "../lib/format.js";
import { icon, button, table, field, input, modal, drawer, kv, tabs, emptyState } from "../components/ui.js";
import { openOverlay, refreshOverlay, closeOverlay, render, toast } from "./kit.js";
import { api } from "./api.js";
import { act, reload } from "./ctx.js";
import { MAKERS, MODELS_ALL, ROUTES, GATEWAY, MODEL_SETTINGS, ROUTE_SETTINGS, COST_MAP, ALIASES } from "./store.js";

// Header names an admin may never add (design D28), lower case; prefixes end with "*". keyconnect-api checks the same
// rules again on save (accounts/route_settings.py).
const HEADER_NEVER = {
  key: ["authorization", "proxy-authorization", "x-api-key", "api-key", "x-goog-api-key", "cookie", "chatgpt-account-id", "openai-organization", "openai-project"],
  ours: ["user-agent", "x-app", "anthropic-beta", "anthropic-version", "host", "content-length", "content-type", "transfer-encoding", "connection", "te", "upgrade",
    "keep-alive", "accept-encoding", "forwarded", "x-forwarded-*", "x-kc-*", "x-keyconnect-*", "x-litellm-*", "litellm-*"],
};

const COLLAPSE_OVER = 30; // more models than this: sections start closed (progressive disclosure)
export const M = { view: "models", q: "", maker: "all", group: "all", open: new Set(), shut: new Set(), drawer: null, edit: null, alias: null, note: "" };
M.fresh = true; // sections open once the first load tells how many models there are

// ---------------------------------------------------------------- derived data
const byId = (id) => MODELS_ALL.find((m) => m.id === id);
const rows = () => MODELS_ALL.filter((m) => !m.base);
const dated = (m) => MODELS_ALL.filter((x) => x.base === m.id);
const shortsOf = (m) => ALIASES.filter((a) => a.target === m.id || byId(a.target)?.base === m.id);
const groupsOf = (m) => m.groups;
const routesOf = (m) => m.routes;
const settingsOf = (m) => MODEL_SETTINGS[m.base || m.id] || {};

const tok = (n) => (!n ? "n/a" : n >= 1e6 ? `${Math.round(n / 1048576)}M` : `${Math.round(n / 1000)}k`);
const usd = (v) => (v == null ? "n/a" : v === 0 ? "Free" : `$${v >= 0.1 ? v.toFixed(2) : String(+v.toPrecision(2))}`);
const CAPS = [["v", "Vision", "Reads images"], ["t", "Tools", "Calls functions"], ["r", "Reasoning", "Thinks before it answers"], ["c", "Prompt caching", "Reuses a cached prompt at a lower price"], ["p", "PDF input", "Reads PDF files"]];

/** Effective timeouts of a model on one route (model, then route, then the gateway), with where each comes from. */
function effective(m, route) {
  const ms = settingsOf(m), rs = (route && ROUTE_SETTINGS[route]) || {};
  const pick = (k) => (ms[k] != null ? [ms[k], "this model"] : rs[k] != null ? [rs[k], `${ROUTES[route].name} route`] : [GATEWAY[k], "gateway default"]);
  return { timeout: pick("timeout"), streamTimeout: pick("streamTimeout") };
}

const filtering = () => !!(M.q.trim() || M.maker !== "all" || M.group !== "all");
function matches(m) {
  const q = M.q.trim().toLowerCase();
  if (M.maker !== "all" && m.maker !== M.maker) return false;
  if (M.group !== "all" && !groupsOf(m).some((g) => g === M.group || g === "All groups")) return false;
  if (!q) return true;
  return [m.id, ...dated(m).map((d) => d.id), ...shortsOf(m).map((a) => a.alias)].some((s) => s.toLowerCase().includes(q));
}
const isOpen = (k) => (filtering() ? !M.shut.has(k) : M.open.has(k));

// ---------------------------------------------------------------- page
const head = () => html`<div class="page-head"><div><h1>Models</h1><p>Models people can call, grouped by who makes them. Open a model for its limits, prices, routes and connection settings.</p></div>
  ${button({ label: "Add short name", icon: "plus", variant: "primary", action: "aliasOpen" })}</div>
  <p class="models-status muted text-sm" data-kc-prices>${icon("refresh", "icon-sm")}<span>${COST_MAP.source ? html`Prices and limits from <b>${COST_MAP.source}</b>, updated ${COST_MAP.version}, ${count(COST_MAP.models, "model")} listed.` : "Prices and limits are not loaded yet."} Checked every hour.</span></p>`;

export function modelsPage() {
  if (M.fresh && MODELS_ALL.length) { M.fresh = false; M.open = new Set(MODELS_ALL.length > COLLAPSE_OVER ? [] : Object.keys(MAKERS)); }
  const all = rows();
  return html`${head()}
  ${tabs([{ id: "models", label: "Models", count: MODELS_ALL.length }, { id: "short", label: "Short names", count: ALIASES.length }], M.view, "mView")}
  ${M.view === "short" ? shortNamesView() : listView(all)}`;
}

function listView(all) {
  const shown = all.filter(matches);
  const n = shown.reduce((s, m) => s + 1 + dated(m).length, 0);
  const groups = [...new Set(MODELS_ALL.flatMap(groupsOf).filter((g) => g !== "All groups"))].sort();
  const sel = (id, label, cur, opts, key) => field({ id, label, control: html`<select class="select" id="${id}" data-change="mFilter" data-key="${key}">${opts.map(([v, l]) => html`<option value="${v}" ${v === cur ? "selected" : ""}>${l}</option>`)}</select>` });
  const makers = Object.keys(MAKERS).filter((k) => shown.some((m) => m.maker === k));
  return html`<div class="toolbar-row">
    ${field({ id: "m-q", label: "Search", control: input({ id: "m-q", value: M.q, placeholder: "model or short name", attrs: 'data-input="mQ" autocomplete="off"' }) })}
    ${sel("m-maker", "Provider", M.maker, [["all", "All providers"], ...Object.entries(MAKERS)], "maker")}
    ${sel("m-group", "Group", M.group, [["all", "All groups"], ...groups.map((g) => [g, g])], "group")}
    <span class="muted text-sm ml-auto" role="status" data-kc-count>Showing ${n} of ${count(MODELS_ALL.length, "model")}</span>
  </div>
  ${makers.length ? html`<div class="pool-sub"><p class="muted text-sm">${MODELS_ALL.length > COLLAPSE_OVER ? `Sections start closed with more than ${COLLAPSE_OVER} models. Search opens the ones that match.` : "Select a model for its details."}</p>
    <div class="tool-actions">${button({ label: "Expand all", size: "sm", variant: "ghost", action: "mAll", attrs: 'data-open="1"' })}${button({ label: "Collapse all", size: "sm", variant: "ghost", action: "mAll", attrs: 'data-open="0"' })}</div></div>
  <div class="stack models-stack">${makers.map((k) => makerPanel(k, shown.filter((m) => m.maker === k), all.filter((m) => m.maker === k)))}</div>`
    : MODELS_ALL.length ? emptyState({ icon: "filter", title: "No model matches", body: "Clear the search or a filter to see more." })
    : emptyState({ icon: "list-details", title: "No models yet", body: "They show up here once someone connects an account." })}`;
}

const COLS = [
  { label: "Model", render: (m) => { const d = dated(m).length, s = shortsOf(m), set = Object.keys(settingsOf(m)).length;
    return html`<button class="link-cell" data-row-main data-action="modelOpen" data-id="${m.id}" title="Details of ${m.id}"><span class="mono-id">${m.name}</span>
      ${d || s.length || set ? html`<small class="model-meta">${s.map((a) => html`<span class="alias-chip" title="Short name">${a.alias}</span>`)}${d ? html`<span>${count(d, "dated version")}</span>` : ""}${set ? html`<span>Own timeouts</span>` : ""}</small>` : ""}</button>`; } },
  { label: "Context", align: "right", value: (m) => m.ctx, render: (m) => html`<span class="tnum">${tok(m.ctx)}</span>` },
  { label: "Max output", align: "right", value: (m) => m.out, render: (m) => html`<span class="tnum">${tok(m.out)}</span>` },
  { label: "Per 1M tokens", labelText: "Per 1M tokens (in / out)", align: "right", value: (m) => m.price.in, render: (m) => html`<span class="tnum nowrap">${usd(m.price.in)} / ${usd(m.price.out)}</span>` },
  { label: "Groups", filter: "choice", value: (m) => { const g = groupsOf(m); return g.length ? g : ["No group yet"]; }, render: (m) => { const g = groupsOf(m); return g.length ? html`<span class="text-sm">${g.join(", ")}</span>` : html`<span class="muted text-sm" title="No active account serves this model">No group yet</span>`; } },
];

function makerPanel(k, shown, all) {
  const id = `mk-${k}`, open = isOpen(k), total = all.reduce((s, m) => s + 1 + dated(m).length, 0);
  const groups = [...new Set(all.flatMap(groupsOf))], routes = [...new Set(all.flatMap(routesOf))].map((r) => ROUTES[r]?.name || r);
  const matched = shown.reduce((s, m) => s + 1 + dated(m).length, 0);
  const sub = html`${filtering() ? `${matched} of ${count(total, "model")} ${total === 1 ? "matches" : "match"}` : count(total, "model")}, ${groups.length ? (groups.includes("All groups") ? "all groups can use them" : `used by ${groups.join(", ")}`) : "no group can use them yet"}${routes.length ? html`<span class="mk-routes">, served by ${routes.join(", ")}</span>` : ""}`;
  return html`<section class="panel prov-panel" aria-labelledby="${id}-h">
    <header class="panel-head prov-head"><h3 id="${id}-h"><button class="prov-toggle" data-action="mToggle" data-id="${k}" aria-expanded="${String(open)}" aria-controls="${id}-body">${icon("chevron-right", "icon-sm prov-chev")}<span>${MAKERS[k]}</span></button></h3>
      <div class="panel-sub">${sub}</div></header>
    <div class="panel-body flush" id="${id}-body" ${open ? "" : "hidden"}>${open ? table({ caption: `${MAKERS[k]} models`, rowMain: true, columns: COLS, rows: shown }) : ""}</div></section>`;
}

function shortNamesView() {
  return html`<p class="muted text-sm">A short name people can call instead of the full model id. It always points to the same provider, so a conversation never switches provider.</p>
  <div class="panel"><div class="panel-body flush">${table({ caption: "Short names", columns: [
    { label: "Short name", render: (a) => html`<b class="mono-id">${a.alias}</b>` },
    { label: "Points to", render: (a) => html`<button class="link-name mono-id" data-action="modelOpen" data-id="${byId(a.target)?.base || a.target}">${a.target}</button>` },
    { label: "Action", align: "right", render: (a) => button({ label: "Remove", size: "sm", variant: "ghost-danger", action: "aliasRm", attrs: `data-alias="${a.alias}" aria-label="Remove short name ${a.alias}"` }) },
  ], rows: ALIASES, empty: emptyState({ icon: "list-details", title: "No short names", body: "Add one so people can call a model by a word." }) })}</div></div>`;
}

// ---------------------------------------------------------------- model drawer
const yesNo = (on) => html`<span class="cando ${on ? "yes" : "no"}">${icon(on ? "circle-check" : "circle-x", "icon-sm")}${on ? "Yes" : "No"}</span>`;
const secs = ([v, from]) => html`<span class="tnum">${v} s</span> <span class="muted">${from}</span>`;
const notEditable = () => [
  ["Keys and endpoint", "Set when the account is connected. A new address would send the key elsewhere, so connect the account again instead."],
  ["Retries", "One gateway retry picks another account. Retries inside one call would hide limits from KeyConnect."],
  ["Message and thinking handling", "Dropping or rewriting parameters would lose messages or break thinking signatures."],
  ["Rate limits and order", "KeyConnect's sharing rules and spare order decide which account answers."],
  ["Prices", `${COST_MAP.source ? `From ${COST_MAP.source}, checked` : "Not loaded yet. Checked"} every hour. KeyConnect counts usage with them.`],
];

function modelBody(m) {
  const ds = dated(m), routes = routesOf(m), eff = effective(m, routes.find((r) => ROUTE_SETTINGS[r]) || routes[0]);
  const e = M.edit?.scope === "model" ? M.edit : null;
  return html`
  ${M.note ? html`<p class="saved-note" role="status">${icon("circle-check", "icon-sm")}${M.note}</p>` : ""}
  <section aria-labelledby="h-short"><div class="row-between"><h3 id="h-short" class="text-sm">Short names</h3>${button({ label: "Add short name", icon: "plus", size: "sm", action: "aliasOpen", attrs: `data-target="${m.id}"` })}</div>
    ${shortsOf(m).length ? html`<ul class="plain-list">${shortsOf(m).map((a) => html`<li><span class="alias"><b>${a.alias}</b>${icon("arrow-right", "icon-sm")}<span class="mono-id">${a.target}</span></span>${button({ label: "Remove", size: "sm", variant: "ghost-danger", action: "aliasRm", attrs: `data-alias="${a.alias}" aria-label="Remove short name ${a.alias}"` })}</li>`)}</ul>` : html`<p class="muted text-sm">None. People call it by its id.</p>`}</section>
  <section aria-labelledby="h-lim"><h3 id="h-lim" class="text-sm">Limits and prices</h3>${kv([
    ["Context", m.ctx ? html`<span class="tnum">${m.ctx.toLocaleString("en-US")} tokens</span>` : "n/a"], ["Max output", m.out ? html`<span class="tnum">${m.out.toLocaleString("en-US")} tokens</span>` : "n/a"],
    ["Per 1M tokens", html`<span class="tnum">${usd(m.price.in)} in, ${usd(m.price.out)} out${m.price.cache != null ? `, ${usd(m.price.cache)} cache read` : ""}</span>`],
    ["Source", COST_MAP.source ? `${COST_MAP.source}, updated ${COST_MAP.version}` : "Not loaded yet"]])}</section>
  <section aria-labelledby="h-can"><h3 id="h-can" class="text-sm">What it can do</h3>${kv(CAPS.map(([c, name, what]) => [html`<span title="${what}">${name}</span>`, yesNo(m.caps.includes(c))]))}</section>
  ${ds.length ? html`<section aria-labelledby="h-dated"><h3 id="h-dated" class="text-sm">Dated versions</h3><ul class="plain-list">${ds.map((d) => html`<li><span class="mono-id">${d.id}</span></li>`)}</ul>
    <p class="muted text-sm">Same data and settings as ${m.name}.</p></section>` : ""}
  <section aria-labelledby="h-routes"><h3 id="h-routes" class="text-sm">Served by</h3>
    ${routes.length ? html`<ul class="route-list">${routes.map((r) => { const R = ROUTES[r], use = m.served?.[r] || { accounts: 0, groups: [] }, rs = ROUTE_SETTINGS[r];
      return html`<li><div class="cell-main"><span><b>${R.name}</b> <span class="muted text-sm">${R.kind === "api" ? "API key" : "subscription sign-in"}</span></span>
        <small>${count(use.accounts, "account")}, ${use.groups.map((g) => g.toLowerCase() === "all groups" ? "all groups" : g).join(", ")}${R.host ? html`, <span class="mono-id">${R.host}</span>` : ""}</small>
        ${rs ? html`<small>${[rs.timeout != null && `whole answer ${rs.timeout} s`, rs.streamTimeout != null && `first byte ${rs.streamTimeout} s`, rs.headers?.length && count(rs.headers.length, "extra header")].filter(Boolean).join(", ")}</small>` : ""}</div>
        ${button({ label: "Route settings", size: "sm", action: "routeOpen", attrs: `data-route="${r}" data-from="${m.id}" aria-label="Settings of the ${R.name} route"` })}</li>`; })}</ul>`
      : html`<p class="muted text-sm">No account serves it right now.</p>`}</section>
  <section aria-labelledby="h-conn"><div class="row-between"><h3 id="h-conn" class="text-sm">Connection settings</h3>${e ? "" : button({ label: "Change for this model", size: "sm", action: "modelEdit", attrs: `data-id="${m.id}"` })}</div>
    ${e ? timeoutFields(e, "this model", m.base ? `${m.name} and its dated versions` : null)
      : kv([["Whole answer", secs(eff.timeout)], ["First byte", secs(eff.streamTimeout)]])}
    ${e ? "" : html`<p class="muted text-sm">First byte also limits the gap between two parts of a streamed answer.${ds.length ? ` Dated versions use the same values.` : ""}</p>`}
    <details class="not-editable"><summary>Set by KeyConnect, not editable here</summary><dl class="kv">${notEditable().map(([k, v]) => html`<dt>${k}</dt><dd>${v}</dd>`)}</dl></details></section>`;
}

// Timeout inputs for model or route edits. Empty = inherit (shown in the hint).
function timeoutFields(e, scope) {
  const inh = e.inherit;
  return html`<div class="form-grid-2">
    ${field({ id: "st-timeout", label: "Whole answer (seconds)", optional: true, error: e.errs.timeout, hint: e.errs.timeout ? "" : `Empty: ${inh.timeout[0]} s, ${inh.timeout[1]}. 30 to 600.`, control: input({ id: "st-timeout", value: e.timeout, invalid: !!e.errs.timeout, attrs: 'inputmode="numeric" autocomplete="off" data-input="stIn" data-k="timeout"' }) })}
    ${field({ id: "st-stream", label: "First byte (seconds)", optional: true, error: e.errs.streamTimeout, hint: e.errs.streamTimeout ? "" : `Empty: ${inh.streamTimeout[0]} s, ${inh.streamTimeout[1]}. 10 to 600.`, control: input({ id: "st-stream", value: e.streamTimeout, invalid: !!e.errs.streamTimeout, attrs: 'inputmode="numeric" autocomplete="off" data-input="stIn" data-k="streamTimeout"' }) })}
  </div><p class="muted text-sm">Applies to ${scope}.</p>
  ${e.saveErr ? html`<p class="error-text" role="alert">${icon("alert-circle", "icon-sm")}${e.saveErr}</p>` : ""}`;
}

// ---------------------------------------------------------------- route view (inside the same drawer)
function routeBody(r) {
  const R = ROUTES[r], e = M.edit, rs = ROUTE_SETTINGS[r] || {}, from = byId(M.drawer.from);
  return html`${button({ label: `Back to ${from.name}`, icon: "arrow-back-up", size: "sm", variant: "ghost", action: "routeBack" })}
  ${M.note ? html`<p class="saved-note" role="status">${icon("circle-check", "icon-sm")}${M.note}</p>` : ""}
  <p class="text-sm">Every request KeyConnect sends through ${R.name} uses these settings, whatever the model. A model's own timeouts win over them.</p>
  ${kv([["Sign-in", R.kind === "api" ? "API key" : "Subscription sign-in"], ["Address", html`<span class="mono-id">${R.host}</span>`], ["LiteLLM route", html`<span class="mono-id">${R.litellm}</span>`],
    ["Accounts", `${R.accounts}, ${R.groups.join(", ")}`]])}
  <section aria-labelledby="h-rt"><h3 id="h-rt" class="text-sm">Timeouts</h3>${timeoutFields(e, `every model on ${R.name}`)}</section>
  <section aria-labelledby="h-hd"><h3 id="h-hd" class="text-sm">Extra headers</h3>
    ${!R.headersAllowed ? html`<p class="muted text-sm">Subscription sign-ins send only what the provider's own app sends.</p>` : headerEditor(e)}</section>
  ${R.own?.length ? html`<p class="muted text-sm">${R.name} also sends its own headers (${R.own.join(", ")}). They can't be changed.</p>` : ""}
  ${rs.timeout == null && rs.streamTimeout == null && !rs.headers?.length ? "" : html`<p class="muted text-sm">Saved settings are written into the route's ${R.accounts === 1 ? "account" : count(R.accounts, "account")} in LiteLLM. An edit made on LiteLLM's own page is put back within a minute.</p>`}`;
}

function headerEditor(e) {
  const list = e.headers.filter((h) => h.state !== "remove");
  return html`${list.length ? html`<ul class="header-list">${list.map((h) => html`<li data-header="${h.name}"><span class="mono-id">${h.name}</span>
      ${h.state === "replace" || h.state === "new" ? html`${field({ id: `hv-${h.name}`, label: `New value for ${h.name}`, error: h.err, control: html`<input class="input" id="hv-${h.name}" type="password" autocomplete="new-password" value="${h.value || ""}" data-input="hdrVal" data-name="${h.name}" ${h.err ? html`aria-invalid="true" aria-describedby="hv-${h.name}-err"` : ""}>` })}`
        : html`<span class="secret-set">${icon("lock", "icon-sm")}Set, hidden</span>${button({ label: "Replace", size: "sm", variant: "ghost", action: "hdrReplace", attrs: `data-name="${h.name}" aria-label="Replace the value of ${h.name}"` })}`}
      ${button({ label: "Remove", size: "sm", variant: "ghost-danger", action: "hdrRemove", attrs: `data-name="${h.name}" aria-label="Remove header ${h.name}"` })}</li>`)}</ul>` : html`<p class="muted text-sm">None.</p>`}
    <div class="form-grid-2 hdr-add">
      ${field({ id: "hd-name", label: "Header name", error: e.addErr?.name, control: input({ id: "hd-name", value: e.addName, invalid: !!e.addErr?.name, attrs: 'autocomplete="off" spellcheck="false" data-input="hdrAdd" data-k="addName"' }) })}
      ${field({ id: "hd-value", label: "Value", error: e.addErr?.value, hint: e.addErr?.value ? "" : "Stored encrypted. Never shown again.", control: html`<input class="input" id="hd-value" type="password" autocomplete="new-password" value="${e.addValue}" data-input="hdrAdd" data-k="addValue" ${e.addErr?.value ? html`aria-invalid="true" aria-describedby="hd-value-err"` : ""}>` })}
    </div>${button({ label: "Add header", icon: "plus", size: "sm", action: "hdrAdd" })}
    <p class="muted text-sm">Up to 10. Keys, cookies and the headers KeyConnect or LiteLLM set can't be added.</p>`;
}

const drawerView = () => {
  const d = M.drawer;
  if (d.kind === "route") {
    const R = ROUTES[d.id], dirty = isDirty(), bad = hasErrors();
    return drawer({ title: `${R.name} route`, sub: `${R.kind === "api" ? "API key" : "Subscription sign-in"}, ${R.host}`, body: routeBody(d.id),
      foot: html`${button({ label: M.edit.conflict ? "Reload" : "Discard", variant: "ghost", action: "editCancel", disabled: !dirty })}${button({ label: "Save", variant: "primary", action: "editSave", disabled: !dirty || bad || M.edit.conflict })}` });
  }
  const m = byId(d.id), e = M.edit?.scope === "model";
  return drawer({ title: m.name, sub: `${MAKERS[m.maker]}, ${m.id}`, body: modelBody(m),
    foot: e ? html`${M.edit.had ? button({ label: "Use the route or gateway values", variant: "ghost", action: "modelClear", disabled: M.edit.conflict }) : ""}${button({ label: M.edit.conflict ? "Reload" : "Cancel", variant: "ghost", action: "editCancel" })}${button({ label: "Save", variant: "primary", action: "editSave", disabled: !isDirty() || hasErrors() || M.edit.conflict })}` : "" });
};

// ---------------------------------------------------------------- edit state and validation
function startEdit(scope, id) {
  const src = scope === "model" ? MODEL_SETTINGS[id] || {} : ROUTE_SETTINGS[id] || {};
  const m = scope === "model" ? byId(id) : null;
  const inherit = scope === "model"
    ? (() => { const r = routesOf(m).find((x) => ROUTE_SETTINGS[x]) || routesOf(m)[0], rs = (r && ROUTE_SETTINGS[r]) || {};
      const p = (k) => (rs[k] != null ? [rs[k], `${ROUTES[r].name} route`] : [GATEWAY[k], "gateway default"]); return { timeout: p("timeout"), streamTimeout: p("streamTimeout") }; })()
    : { timeout: [GATEWAY.timeout, "gateway default"], streamTimeout: [GATEWAY.streamTimeout, "gateway default"] };
  // `was`: what the server compares, so a save never overwrites one made meanwhile
  const was = { ...(src.timeout != null && { timeout: src.timeout }), ...(src.streamTimeout != null && { stream_timeout: src.streamTimeout }), ...(scope === "route" && { headers: (src.headers || []).map((h) => h.name) }) };
  M.edit = { scope, id, inherit, was, had: Object.keys(src).length > 0, timeout: src.timeout != null ? String(src.timeout) : "", streamTimeout: src.streamTimeout != null ? String(src.streamTimeout) : "",
    headers: (src.headers || []).map((h) => ({ name: h.name, state: "keep" })), addName: "", addValue: "", addErr: null, errs: {} };
  validate();
}
function validate() {
  const e = M.edit, errs = {};
  const num = (v, lo) => (v === "" ? null : !/^\d+$/.test(v) ? "Whole seconds, like 120." : +v < lo ? `At least ${lo} s.` : +v > 600 ? "At most 600 s." : null);
  errs.timeout = num(e.timeout, 30); errs.streamTimeout = num(e.streamTimeout, 10);
  const whole = e.timeout !== "" ? +e.timeout : e.inherit.timeout[0];
  if (!errs.streamTimeout && e.streamTimeout !== "" && !errs.timeout && +e.streamTimeout > whole) errs.streamTimeout = "At most the whole-answer timeout.";
  for (const h of e.headers) h.err = (h.state === "replace" || h.state === "new") ? valueErr(h.value || "") : null;
  e.errs = errs;
}
const valueErr = (v) => (!v ? "Enter a value." : v.length > 1024 || !/^[\x20-\x7E]+$/.test(v) ? "1 to 1024 visible characters, no line breaks." : null);
function nameErr(n, e) {
  const low = n.toLowerCase(), never = (list) => list.some((x) => (x.endsWith("*") ? low.startsWith(x.slice(0, -1)) : low === x));
  if (!/^[!#$%&'*+.^_`|~0-9A-Za-z-]{1,64}$/.test(n)) return "Use letters, digits and dashes, up to 64.";
  if (never(HEADER_NEVER.key)) return "KeyConnect sets the key. This header can't be added.";
  if (never(HEADER_NEVER.ours) || (ROUTES[e.id].own || []).some((x) => x.toLowerCase() === low)) return "KeyConnect or LiteLLM sets this header.";
  if (e.headers.some((h) => h.state !== "remove" && h.name.toLowerCase() === low)) return `This route already has ${n}.`;
  if (e.headers.filter((h) => h.state !== "remove").length >= 10) return "At most 10 headers.";
  return null;
}
const hasErrors = () => { const e = M.edit; return !!(e && (e.errs.timeout || e.errs.streamTimeout || e.headers.some((h) => h.err))); };
function isDirty() {
  const e = M.edit; if (!e) return false;
  const src = (e.scope === "model" ? MODEL_SETTINGS[e.id] : ROUTE_SETTINGS[e.id]) || {};
  return e.timeout !== (src.timeout != null ? String(src.timeout) : "") || e.streamTimeout !== (src.streamTimeout != null ? String(src.streamTimeout) : "") || e.headers.some((h) => h.state !== "keep");
}
const shown = () => refreshOverlay(drawerView);
const refused = (e, r) => { e.saveErr = r.error; e.conflict = r.conflict; shown(); };

// ---------------------------------------------------------------- short name dialog
function aliasDialog() {
  const f = M.alias;
  return modal({ title: "Add a short name", body: html`
    <p class="text-sm">People can call the model by this word. It always points to the same provider.</p>
    <div class="stack">${field({ id: "al-name", label: "Short name", error: f.error, hint: f.error ? "" : "One word, like opus.", control: input({ id: "al-name", value: f.name, invalid: !!f.error, attrs: 'autocomplete="off" spellcheck="false" data-input="aliasName"' }) })}
    ${field({ id: "al-target", label: "Points to", control: html`<select class="select" id="al-target" data-change="aliasTarget">${Object.entries(MAKERS).map(([k, label]) => html`<optgroup label="${label}">${MODELS_ALL.filter((m) => m.maker === k).map((m) => html`<option value="${m.id}" ${m.id === f.target ? "selected" : ""}>${m.id}</option>`)}</optgroup>`)}</select>` })}</div>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "aliasCancel" })}${button({ label: "Add", variant: "primary", action: "aliasAdd" })}` });
}
const backToDrawer = () => { if (M.alias?.from) { M.drawer = { kind: "model", id: M.alias.from }; M.alias = null; openOverlay(drawerView); } else { M.alias = null; closeOverlay(); } };

// ---------------------------------------------------------------- actions
export const modelActions = {
  mView: (el) => { M.view = el.dataset.value; render(); },
  mQ: (el) => { M.q = el.value; M.shut.clear(); render(); },
  mFilter: (el) => { M[el.dataset.key] = el.value; M.shut.clear(); render(); },
  mToggle: (el) => { const k = el.dataset.id; const set = filtering() ? M.shut : M.open; const add = filtering() ? isOpen(k) : !isOpen(k);
    add ? set.add(k) : set.delete(k); render(); document.querySelector(`[data-action="mToggle"][data-id="${k}"]`)?.focus(); },
  mAll: (el) => { const open = el.dataset.open === "1"; if (filtering()) M.shut = open ? new Set() : new Set(Object.keys(MAKERS)); else M.open = open ? new Set(Object.keys(MAKERS)) : new Set(); render(); },
  modelOpen: (el) => { M.drawer = { kind: "model", id: el.dataset.id }; M.edit = null; M.note = ""; openOverlay(drawerView); },
  modelEdit: (el) => { startEdit("model", el.dataset.id); M.note = ""; shown(); document.getElementById("st-timeout")?.focus(); },
  routeOpen: (el) => { M.drawer = { kind: "route", id: el.dataset.route, from: el.dataset.from }; M.note = ""; startEdit("route", el.dataset.route); shown(); },
  routeBack: () => { M.drawer = { kind: "model", id: M.drawer.from }; M.edit = null; M.note = ""; shown(); },
  stIn: (el) => { M.edit[el.dataset.k] = el.value.trim(); validate(); shown(); },
  hdrAdd: (el) => { if (el.dataset?.k) { M.edit[el.dataset.k] = el.value; return; } // typing: kept, checked on Add
    const e = M.edit, name = e.addName.trim(), errs = { name: nameErr(name, e), value: valueErr(e.addValue) };
    if (errs.name || errs.value) { e.addErr = errs; return shown(); }
    e.headers.push({ name, state: "new", value: e.addValue }); e.addName = ""; e.addValue = ""; e.addErr = null; validate(); shown(); },
  hdrReplace: (el) => { M.edit.headers.find((h) => h.name === el.dataset.name).state = "replace"; validate(); shown(); document.getElementById(`hv-${el.dataset.name}`)?.focus(); },
  hdrVal: (el) => { const h = M.edit.headers.find((x) => x.name === el.dataset.name); h.value = el.value; validate(); shown(); },
  hdrRemove: (el) => { const e = M.edit, i = e.headers.findIndex((h) => h.name === el.dataset.name); if (e.headers[i].state === "new") e.headers.splice(i, 1); else e.headers[i].state = "remove"; validate(); shown(); },
  editCancel: async () => { if (M.edit.conflict) await reload("models"); // what the other admin saved
    if (M.drawer.kind === "route") startEdit("route", M.drawer.id); else M.edit = null; shown(); },
  modelClear: async () => { const e = M.edit; const r = await act(() => api.clearModelSettings(e.id, e.was), "models");
    if (r?.error) return refused(e, r);
    M.edit = null; M.note = "Saved. This model uses the route or gateway values again."; shown(); render(); },
  editSave: async () => {
    const e = M.edit; validate(); if (hasErrors()) return shown();
    const val = { ...(e.timeout !== "" && { timeout: +e.timeout }), ...(e.streamTimeout !== "" && { stream_timeout: +e.streamTimeout }) };
    e.saveErr = "";
    if (e.scope === "model") {
      const r = await act(() => (Object.keys(val).length ? api.setModelSettings(e.id, { ...val, was: e.was }) : api.clearModelSettings(e.id, e.was)), "models");
      if (r?.error) return refused(e, r);
      M.edit = null; M.note = "Saved. The next request uses it.";
    } else {
      const headers = Object.fromEntries(e.headers.filter((h) => h.state !== "remove").map((h) => [h.name, h.state === "keep" ? null : h.value]));
      const empty = !Object.keys(val).length && !Object.keys(headers).length;
      const r = await act(() => (empty ? api.clearRouteSettings(e.id, e.was) : api.setRouteSettings(e.id, { ...val, headers, was: e.was })), "models");
      if (r?.error) return refused(e, r);
      startEdit("route", e.id); M.note = "Saved. Accounts pick it up within a minute.";
    }
    shown(); render();
  },
  aliasOpen: (el) => { const t = el.dataset.target; M.alias = { name: "", target: t || ALIASES[0]?.target || MODELS_ALL[0]?.id, error: "", from: t ? M.drawer?.id : null }; openOverlay(aliasDialog); },
  aliasName: (el) => { M.alias.name = el.value; },
  aliasTarget: (el) => { M.alias.target = el.value; },
  aliasCancel: () => backToDrawer(),
  aliasAdd: async () => {
    const f = M.alias, name = (document.getElementById("al-name")?.value || "").trim().toLowerCase();
    f.name = name;
    if (!name || name.includes("/") || /\s/.test(name) || name.length > 64) f.error = "A short name is one word without a slash.";
    else if (ALIASES.some((a) => a.alias === name) || MODELS_ALL.some((m) => m.name === name)) f.error = `"${name}" is already used.`;
    else f.error = "";
    if (!f.error) { const r = await act(() => api.setShortName(name, f.target), "models"); if (r?.error) f.error = r.error; }
    if (f.error) { refreshOverlay(aliasDialog); document.getElementById("al-name")?.focus(); return; }
    const fromDrawer = !!f.from; backToDrawer(); render(); if (!fromDrawer) toast(`"${name}" now points to ${f.target}.`);
  },
  aliasRm: async (el) => { const alias = el.dataset.alias; const r = await act(() => api.removeShortName(alias), "models");
    if (r?.error) return toast(r.error, "warn");
    if (M.drawer && document.querySelector("#overlay-root .drawer")) { shown(); render(); } else { render(); toast(`"${alias}" removed.`); } },
};
