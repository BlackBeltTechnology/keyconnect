// Realm-admin pages from spike S3 (docs/research/spikes/s3-admin-scope) and design D20: Models, the provider header
// of Accounts and providers, People (person drawer), Requests (refusals and failovers, searchable), Health (one list
// of checks with safe diagnostics). Plain render functions on fixtures; actions merged by plugin.js.
import { html } from "./lib/html.js";
import { icon, button, badge, quiet, panel, table, field, input, modal, drawer, alert, emptyState, avatar, kv } from "./components/ui.js";
import { openOverlay, refreshOverlay, closeOverlay, render, toast } from "./kit.js";
import { ACCOUNTS, GROUPS, PEOPLE, PROVIDERS, RULES, AUDIT, person } from "./data.js";
import { INVITE_DAYS, INVITE_USES, REALM_INVITE_MAX_DAYS, KEYS, MODEL_CATALOG, HEALTH, FAILOVERS, REFUSED, ALIASES, COST_MAP, PROVIDER_STATE, VERSIONS, ROUTER_SETTINGS, CHECKS } from "./plugin-data.js";
import { accountStatus } from "./views.js";

export const A = { add: null, people: { q: "" }, pd: null, askMenu: null, req: { q: "", kind: "all" }, alias: { name: "", target: MODEL_CATALOG[0].id, error: "" } };

const head = (title, desc, actions = "") => html`<div class="page-head"><div><h1>${title}</h1><p>${desc}</p></div>${actions}</div>`;
const family = (id) => id.split("/")[0];
const log = (action, subject, before, after, group = "realm") => AUDIT.unshift({ t: "Just now", actor: "Ben Okafor", source: "LiteLLM plugin", group, action, subject, before, after });
const stateBadge = (s) => ({ ok: quiet("Healthy"), failing: badge("Refresh failing", "warn", "refresh-alert"), warn: badge("Degraded", "warn", "alert-triangle") })[s];
const serving = (m) => ACCOUNTS.filter((a) => a.models.includes(m) && a.status === "active" && !PROVIDER_STATE[a.provider]?.paused);
const groupsFor = (m) => [...new Set(serving(m).map((a) => a.group))];

// ---------------------------------------------------------------- Setup: Models
export function modelsPage() {
  const f = A.alias;
  return html`${head("Models", "Models people can call, and the short names that point to them. A group can use a model when one of its accounts serves it.")}
  ${panel({ flush: true, body: table({ caption: "Models", columns: [
    { label: "Model", render: (m) => html`<span class="mono-id">${m.id}</span>` },
    { label: "Context", align: "right", render: (m) => html`<span class="tnum">${m.ctx}</span>` },
    { label: "Groups that can use it", render: (m) => (groupsFor(m.id).length ? html`<span class="row gap-1">${groupsFor(m.id).map((g) => badge(g, "accent"))}</span>` : html`<span class="muted text-sm" title="Nobody has an account that serves this model yet">No group yet</span>`) },
  ], rows: MODEL_CATALOG }) })}
  <div class="grid grid-2 mt-4 eq">
    ${panel({ title: "Short names", sub: "A short name people can call instead of the full model id. It always points to the same provider, so a conversation never switches provider.", body: html`
      ${ALIASES.length ? html`<ul class="plain-list">${ALIASES.map((a) => html`<li><span class="alias"><b>${a.alias}</b>${icon("arrow-right", "icon-sm")}<span>${a.target}</span></span>
        ${button({ label: "Remove", size: "sm", variant: "ghost-danger", action: "aliasRm", attrs: `data-alias="${a.alias}"` })}</li>`)}</ul>` : html`<p class="muted text-sm">No short names.</p>`}
      <div class="form-row mt-4">
        ${field({ id: "al-name", label: "Short name", error: f.error, control: input({ id: "al-name", value: f.name, placeholder: "e.g. opus", invalid: !!f.error, attrs: 'data-input="aliasName"' }) })}
        ${field({ id: "al-target", label: "Points to", control: html`<select class="select" id="al-target" data-change="aliasTarget">${MODEL_CATALOG.map((m) => html`<option value="${m.id}" ${m.id === f.target ? "selected" : ""}>${m.id}</option>`)}</select>` })}
        <div class="form-row-btn">${button({ label: "Add", icon: "plus", variant: "primary", action: "aliasAdd" })}</div>
      </div>` })}
    ${panel({ title: "Prices and limits", sub: "Refreshed every hour by KeyConnect.", body: kv([["Source", COST_MAP.source], ["Last update", COST_MAP.version], ["Models listed", COST_MAP.models]]) })}
  </div>`;
}

// ---------------------------------------------------------------- Accounts and providers: one panel per provider
/** Title, state line and pause action of one provider group on the Accounts and providers page. */
export function providerHead(id) {
  const h = HEALTH.providers.find((x) => x.provider === id) || {};
  const accts = ACCOUNTS.filter((a) => a.provider === id), paused = PROVIDER_STATE[id]?.paused;
  const failing = accts.filter((a) => a.status === "refresh_failing").length;
  const state = paused ? "Paused for everyone" : failing ? `${failing} refresh failing` : "Working";
  return {
    title: PROVIDERS[id].name,
    sub: `${accts.length} ${accts.length === 1 ? "account" : "accounts"} · ${state} · errors last hour ${h.errors || "0.0%"} · slowest 5% take ${h.p95 || "n/a"}`,
    actions: paused ? button({ label: "Resume", size: "sm", icon: "player-play", action: "provResume", attrs: `data-id="${id}" aria-label="Resume ${PROVIDERS[id].name}"` })
      : button({ label: "Pause", size: "sm", icon: "player-pause", action: "provPause", attrs: `data-id="${id}" aria-label="Pause ${PROVIDERS[id].name}"` }),
  };
}

const sharedForm = () => modal({ title: "Add a provider shared with all groups", body: html`
  <p class="text-sm">A pay-per-token key the company pays for. Every group can use it after their own accounts and their group's spare tokens, each group up to its cap. Subscription sign-ins (Claude, ChatGPT and the like) can't be shared with all groups: their terms are for one person.</p>
  ${A.sharedErr ? alert({ tone: "danger", body: A.sharedErr }) : ""}
  <div class="stack mt-4">
    ${field({ id: "sp-prov", label: "Provider", control: html`<select class="select" id="sp-prov"><option>DeepSeek</option><option>OpenAI API</option><option>Mistral</option><option>Anthropic API</option></select>` })}
    ${field({ id: "sp-name", label: "Name", optional: true, hint: "Shown in the list and to every group. Empty: the provider with \"(shared)\", e.g. \"DeepSeek (shared)\".", control: input({ id: "sp-name", value: A.sharedName || "", placeholder: "Company DeepSeek key", attrs: 'maxlength="40" autocomplete="off"' }) })}
    ${field({ id: "sp-key", label: "API key", hint: "Checked with one call, stored encrypted, never shown again.", control: html`<input class="input" id="sp-key" type="password" autocomplete="off" placeholder="sk-...">` })}
    ${field({ id: "sp-budget", label: "Weekly budget", control: input({ id: "sp-budget", value: "200", attrs: 'inputmode="decimal"' }) })}
    ${field({ id: "sp-cap", label: "Each group may use", hint: "An even split by default. Change it per group in the provider's caps later.", control: html`<select class="select" id="sp-cap"><option>An even share (a third each)</option><option>Up to half each</option><option>No cap</option></select>` })}
  </div>`,
  foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "Check and add", variant: "primary", action: "sharedAddOk" })}` });

// ---------------------------------------------------------------- People and access: People (drawer per person)
export function peoplePage() {
  const q = A.people.q.toLowerCase();
  const rows = PEOPLE.filter((p) => (!q || `${p.name} ${p.email} ${p.home || ""}`.toLowerCase().includes(q)));
  const role = (p) => (p.suspended ? badge("Suspended", "danger", "circle-x") : p.roles.includes("admin") ? badge("Realm admin", "accent") : p.roles.includes("group-admin") ? badge("Group admin", "outline") : quiet("Member", false));
  return html`${head("People", "Everyone in KeyConnect. Add people with a temporary password or an invite link. Open a person to move them to another group, give or take a role, or cut their access in one step.",
    html`<div class="row">${button({ label: "Add people", icon: "plus", variant: "primary", action: "addOpen" })}</div>`)}
  <div class="toolbar-row">${field({ id: "pp-q", label: "Search", control: input({ id: "pp-q", value: A.people.q, placeholder: "name, email or group", attrs: 'data-input="peopleQ"' }) })}<span class="muted text-sm ml-auto">${rows.length} people</span></div>
  ${panel({ flush: true, body: table({ caption: "People", rowMain: true, columns: [
    { label: "Person", render: (p) => html`<div class="row">${avatar(p.name, true)}<div class="cell-main"><button class="link-name" data-row-main data-action="personOpen" data-id="${p.id}">${p.name}</button><small>${p.email}</small></div></div>` },
    { label: "Group", render: (p) => html`${p.home || html`<span class="muted">None</span>`}${p.askOnly.length ? html`<div class="muted text-xs">also asks for tokens in ${p.askOnly.join(", ")}</div>` : ""}` },
    { label: "Role", render: role },
    { label: "Keys", align: "right", render: (p) => html`<span class="tnum">${KEYS.filter((k) => k.owner === p.id).length}</span>` },
    { label: "Accounts", align: "right", render: (p) => html`<span class="tnum">${ACCOUNTS.filter((a) => a.owner === p.id).length}</span>` },
  ], rows, empty: emptyState({ icon: "users", title: "Nobody matches", body: "Try another name or group." }) }) })}
  <p class="muted text-sm panel-note">After their first sign-in, names, emails and passwords are their own, in their account settings.</p>`;
}

// Add people: one person with a temporary password, or an invite link for many. Both pick the home group.
const TEMP_PW = "maple-orbit-42-quill", TEMP_PW2 = "cedar-lumen-17-brisk";
const LINK = "https://keyconnect.northwind.dev/join/Hq4mZt8VnR0kXa7cL2wP5eJy";
const addDialog = () => {
  const a = A.add, foot = (primary) => html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${primary}`;
  const groupSel = html`<select class="select" id="ad-group" data-change="addField" data-k="group">${GROUPS.map((g) => html`<option value="${g.name}" ${g.name === a.group ? "selected" : ""}>${g.name}</option>`)}</select>`;
  if (a.done === "user") return modal({ title: `${a.name} was added to ${a.group}`, body: html`
    <p class="text-sm">Send ${a.name.split(" ")[0]} the email and this temporary password. At the first sign-in they choose their own password.</p>
    ${kv([["Email", a.email], ["Sign in at", "keyconnect.northwind.dev"]])}
    <div class="copyable copy-wrap mt-3"><code tabindex="0" class="secret">${TEMP_PW}</code>${button({ label: "Copy", size: "sm", action: "addCopy" })}</div>
    <p class="muted text-sm mt-2">Shown once. If it gets lost, open ${a.name.split(" ")[0]} in People and set a new one.</p>`,
    foot: button({ label: "Done", variant: "primary", action: "close-overlay" }) });
  if (a.done === "link") return modal({ title: `Invite link for ${a.group}`, body: html`
    <p class="text-sm">Anyone with this link can make an account and join ${a.group} until it expires${a.uses ? ` or ${a.uses} people have used it` : ""}.</p>
    <div class="copyable copy-wrap mt-3"><code tabindex="0" class="secret">${LINK}</code>${button({ label: "Copy", size: "sm", action: "addCopy" })}</div>
    <p class="muted text-sm mt-2">Shown once. If it leaks, revoke it on the group's page and make a new one.</p>`,
    foot: button({ label: "Done", variant: "primary", action: "close-overlay" }) });
  const how = html`<div class="choice-2" role="radiogroup" aria-label="How to add">${[["user", "One person", "Email and a temporary password. They can sign in right away."], ["link", "Invite link", "One link for many people. Each makes their own account."]].map(([v, t, d]) => html`
    <label class="radio-card"><input type="radio" name="ad-how" value="${v}" data-change="addHow" ${a.how === v ? "checked" : ""}><span class="stack gap-1"><b>${t}</b><small class="muted text-sm">${d}</small></span></label>`)}</div>`;
  const body = a.how === "user" ? html`
      ${field({ id: "ad-name", label: "Name", error: a.nameErr, control: input({ id: "ad-name", value: a.name, invalid: !!a.nameErr, attrs: 'data-input="addField" data-k="name" autocomplete="off"' }) })}
      ${field({ id: "ad-email", label: "Email", error: a.error, control: input({ id: "ad-email", type: "email", value: a.email, invalid: !!a.error, attrs: 'data-input="addField" data-k="email" autocomplete="off"' }) })}
      ${field({ id: "ad-group", label: "Home group", control: groupSel })}
      <label class="check-inline"><input type="checkbox" data-change="addField" data-k="ga" ${a.ga ? "checked" : ""}> Group admin of ${a.group}</label>`
    : html`
      ${field({ id: "ad-group", label: "Joins group", control: groupSel })}
      ${field({ id: "ad-days", label: "Expires after", hint: `Your settings allow at most ${REALM_INVITE_MAX_DAYS} days.`, control: html`<select class="select" id="ad-days" data-change="addField" data-k="days">${INVITE_DAYS.map(([v, t]) => html`<option value="${v}" ${v === a.days ? "selected" : ""}>${t}</option>`)}</select>` })}
      ${field({ id: "ad-uses", label: "How many people can use it", control: html`<select class="select" id="ad-uses" data-change="addField" data-k="uses">${INVITE_USES.map(([v, t]) => html`<option value="${v}" ${v === String(a.uses ?? "") ? "selected" : ""}>${t}</option>`)}</select>` })}`;
  return modal({ title: "Add people", body: html`<div class="stack">${how}${body}</div>`,
    foot: foot(button({ label: a.how === "user" ? "Add person" : "Create link", variant: "primary", action: "addSave" })) });
};

const personDrawer = (id) => () => {
  const p = person(id), keys = KEYS.filter((k) => k.owner === id), accts = ACCOUNTS.filter((a) => a.owner === id);
  const gifts = ACCOUNTS.flatMap((a) => a.gifts.filter((g) => g.to === id || a.owner === id).map((g) => ({ g, a })));
  const activeAccts = accts.filter((a) => a.status !== "admin_disabled");
  const isAdmin = p.roles.includes("admin"), isGA = p.roles.includes("group-admin");
  const homeSel = html`<select class="select" id="pd-home" data-change="pdHome" data-id="${id}" aria-label="Home group">${p.home ? "" : html`<option value="" selected disabled>Choose a group</option>`}${GROUPS.map((g) => html`<option value="${g.name}" ${g.name === p.home ? "selected" : ""}>${g.name}</option>`)}</select>`;
  return drawer({ title: p.name, sub: `${p.email} · ${p.home}${p.suspended ? " · suspended" : ""}`, body: html`
    <h3 class="text-sm">Membership</h3>
    <div class="pd-rows">
      <div class="pd-row"><span>Home group</span>${homeSel}</div>
      <div class="pd-row"><span>Can also ask in</span><span class="pd-ask">${p.askOnly.map((g) => html`<span class="chip">${g}${button({ icon: "x", size: "sm", variant: "ghost", title: `Remove ${g}`, action: "pdAskRm", attrs: `data-id="${id}" data-g="${g}"` })}</span>`)}
        ${(() => { const rest = GROUPS.filter((g) => g.name !== p.home && !p.askOnly.includes(g.name)); return rest.length ? html`<span class="ask-add">${button({ icon: "plus", size: "sm", label: p.askOnly.length ? "" : "Add group", title: "Add a group to ask in", action: "pdAskMenu", attrs: `data-id="${id}" aria-expanded="${String(A.askMenu === id)}" aria-haspopup="true"` })}
          ${A.askMenu === id ? html`<span class="ask-menu" role="menu" aria-label="Groups to ask in">${rest.map((g) => html`<button type="button" role="menuitem" class="ask-item" data-action="pdAskAdd" data-id="${id}" data-g="${g.name}">${icon("plus", "icon-sm")}${g.name}</button>`)}</span>` : ""}</span>` : p.askOnly.length ? "" : html`<span class="muted text-sm">No other groups</span>`; })()}</span></div>
      <div class="pd-row"><span>Roles</span><span class="pd-roles">
        <label class="check-inline"><input type="checkbox" data-change="pdRole" data-id="${id}" data-role="admin" ${isAdmin ? "checked" : ""}> Realm admin</label>
        <label class="check-inline"><input type="checkbox" data-change="pdRole" data-id="${id}" data-role="group-admin" ${isGA ? "checked" : ""} > Group admin of ${p.home}</label></span></div>
    </div>
    <h3 class="text-sm">Keys</h3>${keys.length ? html`<ul class="plain-list">${keys.map((k) => html`<li><span class="cell-main"><span>${k.name}</span><small>last used ${k.lastUsed}</small></span>${k.status === "active" ? quiet("Active") : badge("Suspended", "warn")}</li>`)}</ul>` : html`<p class="muted text-sm">No keys.</p>`}
    <h3 class="text-sm">Accounts</h3>${accts.length ? html`<ul class="plain-list">${accts.map((a) => html`<li><span class="cell-main"><span>${a.name}</span><small>${a.tier}</small></span>${accountStatus(a)}</li>`)}</ul>` : html`<p class="muted text-sm">No accounts.</p>`}
    <h3 class="text-sm">Gifts</h3>${gifts.length ? html`<ul class="plain-list">${gifts.map(({ g, a }) => html`<li><span>${person(a.owner).name} gives ${person(g.to).name} ${g.pct}% of ${a.name}</span></li>`)}</ul>` : html`<p class="muted text-sm">No gifts.</p>`}
    <h3 class="text-sm">Sign-in</h3>${A.pw === id ? html`<p class="text-sm">New temporary password for ${p.name.split(" ")[0]}. Their old password stops working; at the next sign-in they choose their own.</p>
      <div class="copyable copy-wrap mt-2"><code tabindex="0" class="secret">${TEMP_PW2}</code>${button({ label: "Copy", size: "sm", action: "addCopy" })}</div><p class="muted text-xs mt-2">Shown once.</p>`
      : html`<div class="row-between"><span class="muted text-sm">Forgot their password, or never got the first one?</span>${button({ label: "Set a temporary password", size: "sm", action: "pdTempPw", attrs: `data-id="${id}"` })}</div>`}`,
    foot: html`${p.suspended ? button({ label: "Restore access", variant: "primary", action: "pdRestore", attrs: `data-id="${id}"` }) : button({ label: "Suspend", variant: "danger", action: "pdSuspend", attrs: `data-id="${id}"` })}
      ${keys.length ? button({ label: `Revoke all keys (${keys.length})`, action: "personRevoke", attrs: `data-id="${id}"` }) : ""}
      ${activeAccts.length ? button({ label: `Pause all accounts (${activeAccts.length})`, action: "personPause", attrs: `data-id="${id}"` }) : ""}` });
};

/** Confirmation for a change with effects, then the change (membership service in the real product). */
const confirmChange = (title, effects, okLabel, okAction, attrs, danger) => openOverlay(() => modal({ title, body: html`<p>This takes effect at once:</p><ul class="effects">${effects.map((e) => html`<li>${e}</li>`)}</ul>`,
  foot: html`${button({ label: "Cancel", variant: "ghost", action: "pdCancel", attrs })}${button({ label: okLabel, variant: danger ? "danger" : "primary", action: okAction, attrs })}` }));
const n = (k, one, many = `${one}s`) => `${k} ${k === 1 ? one : many}`;
const v = (k, one, many) => (k === 1 ? one : many);
const moveEffects = (p, to) => {
  const gifts = ACCOUNTS.reduce((n, a) => n + a.gifts.filter((g) => g.to === p.id || a.owner === p.id).length, 0);
  const keys = KEYS.filter((k) => k.owner === p.id).length, accts = ACCOUNTS.filter((a) => a.owner === p.id).length;
  if (!p.home) return [`${p.name} gets access to ${to}: keys, accounts and the group's spare tokens`];
  return [`${n(keys, "key")} and ${n(accts, "account")} move to ${to}`, `${gifts ? n(gifts, "gift") + " and open asks end" : "open asks end"}`, ...(p.roles.includes("group-admin") ? [`they stop being group admin of ${p.home}`] : [])];
};

// ---------------------------------------------------------------- Operations: Requests (refusals and failovers)
export function requestsPage() {
  const f = A.req, q = f.q.toLowerCase();
  const rows = FAILOVERS.filter((r) => (f.kind === "all" || (f.kind === "refused") === (r.to === "none")) && (!q || `${person(r.who).name} ${person(r.who).home} ${r.from} ${r.why}`.toLowerCase().includes(q)));
  const refused = FAILOVERS.filter((r) => r.to === "none").length;
  return html`${head("Requests", "Requests that moved to another account or were refused, last 7 days. Use it when someone asks why a request failed.")}
  <p class="summary-line mb-4"><b>${FAILOVERS.length - refused}</b> moved to another account · <b>${refused}</b> refused with a retry time · <span class="summary-ok">${icon("circle-check", "icon-sm")}<b>0</b> lost without an answer</span></p>
  <div class="toolbar-row">
    ${field({ id: "rq-q", label: "Person or group", control: input({ id: "rq-q", value: f.q, placeholder: "for example Bob", attrs: 'data-input="reqQ"' }) })}
    ${field({ id: "rq-kind", label: "Show", control: html`<select class="select" id="rq-kind" data-change="reqKind">${[["all", "Moved and refused"], ["refused", "Refused only"], ["moved", "Moved only"]].map(([v, l]) => html`<option value="${v}" ${v === f.kind ? "selected" : ""}>${l}</option>`)}</select>` })}
    <span class="muted text-sm ml-auto">${rows.length} requests</span>
  </div>
  ${panel({ flush: true, body: table({ caption: "Requests", columns: [
    { label: "When", render: (r) => html`<span class="nowrap text-sm">${r.t}</span>` },
    { label: "Person", render: (r) => html`<div class="cell-main"><span>${person(r.who).name}</span><small>${person(r.who).home}</small></div>` },
    { label: "What happened", render: (r) => html`<div class="cell-main"><span>${r.to === "none" ? html`Refused: ${r.why.toLowerCase()}` : html`Moved from ${r.from} to ${r.to}`}</span><small>${r.to === "none" ? r.turn.replace("429 keyconnect_no_room, ", "Told to ") : `${r.why}. ${r.turn}.`}</small></div>` },
    { label: "Result", align: "right", render: (r) => (r.to === "none" ? badge("Refused", "warn", "circle-x") : quiet("Moved")) },
  ], rows, empty: emptyState({ icon: "filter", title: "No request matches", body: "Clear the search to see all." }) }) })}`;
}

// ---------------------------------------------------------------- Operations: Health
/** One list of checks, issues first and open; each opens to the diagnostics it can safely give (no raw errors). */
export function healthPage() {
  const list = [...CHECKS].sort((a, b) => a.ok - b.ok);
  const issues = list.filter((c) => !c.ok).length;
  const details = (c) => c.refused ? table({ caption: "Refused LiteLLM writes", columns: [
      { label: "When", render: (r) => html`<span class="nowrap text-sm">${r.t}</span>` },
      { label: "Admin", render: (r) => r.who },
      { label: "LiteLLM page", render: (r) => r.page },
      { label: "Request", render: (r) => html`<span class="mono-id nowrap">${r.method} ${r.path}</span>` },
    ], rows: REFUSED })
    : c.versions ? kv(VERSIONS.map((v) => [v.name, html`<span class="cell-main"><span>${v.v}</span><small>${v.note}</small></span>`]))
    : c.router ? kv(ROUTER_SETTINGS.map(([k, v]) => [k, v]))
    : kv(c.diag);
  return html`${head("Health", `${issues ? `${issues} ${issues === 1 ? "check needs" : "checks need"} attention.` : "Everything is working."} Checks run every 30 seconds; open one for its details.`)}
  ${(() => { const item = (c) => html`<li><details class="check" ${c.ok ? "" : "open"}>
    <summary><span class="check-name">${c.name}</span><span class="check-line muted text-sm">${c.line}</span>
      ${c.ok ? quiet("Healthy") : badge("Issue", "warn", "alert-triangle")}${icon("chevron-down", "icon-sm check-chev")}</summary>
    <div class="check-body">${details(c)}</div></details></li>`;
    const bad = list.filter((c) => !c.ok), good = list.filter((c) => c.ok);
    return html`${bad.length ? html`<ul class="checks" aria-label="Checks that need attention">${bad.map(item)}</ul>` : ""}
    <details class="checks-ok" ${bad.length ? "" : "open"}><summary>${quiet(`${good.length} checks healthy`)}${icon("chevron-down", "icon-sm check-chev")}</summary>
      <ul class="checks" aria-label="Healthy checks">${good.map(item)}</ul></details>`; })()}
  <p class="muted text-sm panel-note">Details show status codes and times only. Error texts stay in the server log under the correlation id.</p>`;
}

// ---------------------------------------------------------------- actions
export const adminActions = {
  aliasName: (el) => { A.alias.name = el.value.trim(); },
  aliasTarget: (el) => { A.alias.target = el.value; },
  aliasAdd: () => {
    const f = A.alias, name = (document.getElementById("al-name")?.value || "").trim().toLowerCase();
    f.name = name;
    if (!/^[a-z0-9][a-z0-9.-]{1,30}$/.test(name)) { f.error = "Use 2 to 31 letters, digits, dots or dashes."; return render(); }
    if (ALIASES.some((a) => a.alias === name) || MODEL_CATALOG.some((m) => m.id.split("/")[1] === name)) { f.error = `"${name}" is already used.`; return render(); }
    const same = ALIASES.find((a) => a.alias === name);
    if (same && family(same.target) !== family(f.target)) { f.error = "A short name can't switch provider."; return render(); }
    ALIASES.push({ alias: name, target: f.target }); log("Short name added", name, "", f.target);
    A.alias = { name: "", target: f.target, error: "" }; render(); toast(`"${name}" now points to ${f.target}.`);
  },
  aliasRm: (el) => { const i = ALIASES.findIndex((a) => a.alias === el.dataset.alias); const [a] = ALIASES.splice(i, 1); log("Short name removed", a.alias, a.target, ""); render(); toast(`"${a.alias}" removed.`); },
  provPause: (el) => { const id = el.dataset.id, n = ACCOUNTS.filter((a) => a.provider === id).length; openOverlay(() => modal({ title: `Pause ${PROVIDERS[id].name} for everyone?`,
    body: html`<p>KeyConnect stops sending requests to all ${n} ${PROVIDERS[id].name} ${n === 1 ? "account" : "accounts"} at once and uses other providers. Ongoing conversations on them move and keep their thinking. Owners see "Provider paused by an admin".</p>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: `Pause ${PROVIDERS[id].name}`, variant: "danger", action: "provPauseOk", attrs: `data-id="${id}"` })}` })); },
  provPauseOk: (el) => { const id = el.dataset.id; PROVIDER_STATE[id].paused = true; log("Provider paused", PROVIDERS[id].name, "working", "paused for everyone"); closeOverlay(); },
  provResume: (el) => { const id = el.dataset.id; PROVIDER_STATE[id].paused = false; log("Provider resumed", PROVIDERS[id].name, "paused for everyone", "working"); render(); },
  sharedAdd: () => { A.sharedErr = ""; A.sharedName = ""; openOverlay(sharedForm); },
  sharedAddOk: () => { // account-name rules (server/api accounts/naming): 1-40 characters, unique regardless of case
    const prov = document.getElementById("sp-prov").value;
    A.sharedName = document.getElementById("sp-name").value;
    const name = A.sharedName.trim() || `${prov} (shared)`;
    const dup = ACCOUNTS.find((a) => a.shared && a.name.toLowerCase() === name.toLowerCase());
    if (dup) { A.sharedErr = `You already have an account named '${dup.name}'.`; return refreshOverlay(sharedForm); }
    ACCOUNTS.push({ ...ACCOUNTS.find((a) => a.id === "a-shared-deepseek"), id: `a-shared-${ACCOUNTS.length}`, name, keyEnd: "91ab", inflight: 0, spent7d: 0, groupSpent: {} });
    log("Shared provider added", `${name} · key ends 91ab`, "", "shared with all groups, $200 per week"); closeOverlay(); render();
    toast(`${name} is shared with all groups. Each group may use a third of $200 a week.`); },
  pdHome: (el) => { const p = person(el.dataset.id), to = el.value; A.pd = { id: p.id, to };
    confirmChange(p.home ? `Move ${p.name} to ${to}?` : `Add ${p.name} to ${to}?`, moveEffects(p, to), p.home ? "Move" : "Add", "pdHomeOk", `data-id="${p.id}"`, false); },
  pdHomeOk: (el) => { const p = person(el.dataset.id), to = A.pd.to, from = p.home; p.home = to; p.askOnly = p.askOnly.filter((g) => g !== to); if (from !== to) p.roles = p.roles.filter((r) => r !== "group-admin");
    log("Home group changed", p.name, from || "", to, to); A.pd = null; refreshOverlay(personDrawer(p.id)); },
  pdCancel: (el) => { A.pd = null; refreshOverlay(personDrawer(el.dataset.id)); },
  pdAskMenu: (el) => { A.askMenu = A.askMenu === el.dataset.id ? null : el.dataset.id; refreshOverlay(personDrawer(el.dataset.id)); },
  pdAskAdd: (el) => { const p = person(el.dataset.id), g = el.dataset.g; p.askOnly.push(g); log("Ask-only group added", p.name, "", g, g);
    A.askMenu = null; refreshOverlay(personDrawer(p.id));
    (document.querySelector('#overlay-root [data-action="pdAskMenu"]') || document.querySelector("#overlay-root [role=dialog]"))?.focus(); },
  pdAskRm: (el) => { const p = person(el.dataset.id), g = el.dataset.g; p.askOnly = p.askOnly.filter((x) => x !== g); log("Ask-only group removed", p.name, g, "", g); refreshOverlay(personDrawer(p.id));
    (document.querySelector('#overlay-root [data-action="pdAskMenu"]') || document.querySelector("#overlay-root [role=dialog]"))?.focus(); },
  pdRole: (el) => { const p = person(el.dataset.id), role = el.dataset.role, on = el.checked, label = role === "admin" ? "realm admin" : `group admin of ${p.home}`;
    if (!on && role === "admin" && PEOPLE.filter((x) => x.roles.includes("admin")).length === 1) { el.checked = true; return toast("Appoint another realm admin first.", "warn"); }
    p.roles = on ? [...p.roles, role] : p.roles.filter((r) => r !== role); log(on ? "Role granted" : "Role removed", p.name, on ? "" : label, on ? label : "", p.home || "realm"); refreshOverlay(personDrawer(p.id)); },
  pdSuspend: (el) => { const p = person(el.dataset.id); confirmChange(`Suspend ${p.name}?`, [`${n(KEYS.filter((k) => k.owner === p.id).length, "key")} ${v(KEYS.filter((k) => k.owner === p.id).length, "stops", "stop")} working within a minute`, `${n(ACCOUNTS.filter((a) => a.owner === p.id).length, "account")} ${v(ACCOUNTS.filter((a) => a.owner === p.id).length, "pauses", "pause")} and gifts end`, "web and desktop sessions are signed out", "they can still sign in and see \"Your access is suspended\""], "Suspend", "pdSuspendOk", `data-id="${p.id}"`, true); },
  pdSuspendOk: (el) => { const p = person(el.dataset.id); p.suspended = true; log("Person suspended", p.name, "active", "suspended", p.home || "realm"); refreshOverlay(personDrawer(p.id)); },
  pdRestore: (el) => { const p = person(el.dataset.id); p.suspended = false; log("Person restored", p.name, "suspended", "active", p.home || "realm"); refreshOverlay(personDrawer(p.id)); },
  peopleQ: (el) => { A.people.q = el.value; render(); },
  addOpen: () => { A.add = { how: "user", name: "", email: "", group: GROUPS[0].name, ga: false, days: "7", uses: 10, error: "" }; openOverlay(addDialog); },
  addHow: (el) => { A.add.how = el.value; A.add.error = ""; refreshOverlay(addDialog); },
  addField: (el) => { const k = el.dataset.k; A.add[k] = el.type === "checkbox" ? el.checked : k === "uses" ? (el.value ? Number(el.value) : null) : el.value;
    if (el.tagName === "SELECT" || el.type === "checkbox") refreshOverlay(addDialog); },
  addSave: () => { const a = A.add;
    if (a.how === "user") {
      const email = a.email.trim().toLowerCase();
      a.nameErr = a.name.trim() ? "" : "Enter their name.";
      a.error = !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email) ? "Enter an email like name@company.com." : PEOPLE.some((p) => p.email === email) ? "Someone with this email is already in KeyConnect." : "";
      if (a.nameErr || a.error) { refreshOverlay(addDialog); document.getElementById(a.nameErr ? "ad-name" : "ad-email")?.focus(); return; }
      a.name = a.name.trim(); a.email = email;
      PEOPLE.push({ id: `u-n${PEOPLE.length}`, name: a.name, email, home: a.group, askOnly: [], roles: a.ga ? ["group-admin"] : [], lastActive: null });
      log("Person added", a.name, "", `${a.group}${a.ga ? ", group admin" : ""}, temporary password`, a.group);
    } else log("Invite link created", `Link for ${a.group}`, "", `expires in ${a.days} ${a.days === "1" ? "day" : "days"}, ${a.uses ? `up to ${a.uses} people` : "no limit"}`, a.group);
    a.done = a.how; refreshOverlay(addDialog); render(); },
  addCopy: () => toast("Copied."),
  personOpen: (el) => { A.askMenu = null; A.pw = null; openOverlay(personDrawer(el.dataset.id)); },
  pdTempPw: (el) => { const p = person(el.dataset.id); A.pw = p.id; log("Temporary password set", p.name, "", "must change at next sign-in", p.home); refreshOverlay(personDrawer(p.id));
    document.querySelector("#overlay-root .secret")?.focus(); },
  personRevoke: (el) => { const id = el.dataset.id, n = KEYS.filter((k) => k.owner === id).length; openOverlay(() => modal({ title: `Revoke all of ${person(id).name}'s keys?`,
    body: html`<p>All ${n} keys stop working at once on every server and can't be restored. ${person(id).name.split(" ")[0]} is notified and can create new keys after signing in again.</p>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: `Revoke ${n} keys`, variant: "danger", action: "personRevokeOk", attrs: `data-id="${id}"` })}` })); },
  personRevokeOk: (el) => { const id = el.dataset.id; let n = 0; for (let i = KEYS.length - 1; i >= 0; i--) if (KEYS[i].owner === id) { KEYS.splice(i, 1); n++; } log("All keys revoked", person(id).name, `${n} keys`, "none", person(id).home); closeOverlay(); toast(`${n} keys revoked. ${person(id).name} is notified.`); },
  personPause: (el) => { const id = el.dataset.id; const list = ACCOUNTS.filter((a) => a.owner === id && a.status !== "admin_disabled"); list.forEach((a) => { a.status = "admin_disabled"; }); log("All accounts paused", person(id).name, `${list.length} active`, "paused by an admin", person(id).home); closeOverlay(); toast(`${list.length} of ${person(id).name}'s accounts are paused for everyone.`); },
  reqQ: (el) => { A.req.q = el.value; render(); },
  reqKind: (el) => { A.req.kind = el.value; render(); },
};
