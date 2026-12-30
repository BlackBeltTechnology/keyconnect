// Realm-admin pages (spike S3, design D20/D21), ported from the approved mock (mockups/admin-surfaces/js/plugin-admin.js):
// the provider header of Accounts and providers, People (person drawer, Add people), Requests, Health.
import { html } from "../lib/html.js";
import { count } from "../lib/format.js";
import { icon, button, badge, quiet, panel, table, field, input, modal, drawer, alert, emptyState, avatar, kv } from "../components/ui.js";
import { openOverlay, refreshOverlay, closeOverlay, render, toast } from "./kit.js";
import { api } from "./api.js";
import { S, act, message } from "./ctx.js";
import { GROUPS, PEOPLE, PROVIDERS, CHECKS, REFUSED, VERSIONS, ROUTER_SETTINGS, REQUESTS, REQUEST_COUNTS, INVITE, INVITE_USES, ME, person, gid, inviteDays, lifetimeOf } from "./store.js";
import { accountStatus } from "./views.js";
import { keysPanel } from "./pages.js";

export const A = { add: null, pd: null, menu: null, roleErr: null, pw: null, noKeys: null, detail: null };

const head = (title, desc, actions = "") => html`<div class="page-head"><div><h1>${title}</h1><p>${desc}</p></div>${actions}</div>`;

// ---------------------------------------------------------------- People and access: People
export function peoplePage() {
  const roleName = (p) => (p.suspended ? "Suspended" : p.roles.includes("admin") ? "Realm admin" : p.roles.includes("group-admin") ? "Group admin" : "Member");
  const role = (p) => (p.suspended ? badge("Suspended", "danger", "circle-x") : p.roles.includes("admin") ? badge("Realm admin", "accent") : p.roles.includes("group-admin") ? badge("Group admin", "outline") : quiet("Member", false));
  return html`${head("People", "Everyone in KeyConnect. Open a person to change their group, role or access.",
    html`<div class="row">${button({ label: "Add people", icon: "plus", variant: "primary", action: "addOpen" })}</div>`)}
  ${panel({ flush: true, body: table({ caption: "People", rowMain: true, columns: [
    { label: "Person", render: (p) => html`<div class="row">${avatar(p.name, true)}<div class="cell-main"><button class="link-name" data-row-main data-action="personOpen" data-id="${p.id}">${p.name}</button><small>${p.email}${p.email && !p.emailVerified ? html` <span class="faint" title="They typed this email when signing up. Nobody checked it.">(not confirmed)</span>` : ""}</small></div></div>` },
    { label: "Group", filter: "choice", value: (p) => [p.home || "None", ...p.askOnly], render: (p) => html`${p.home || html`<span class="muted">None</span>`}${p.askOnly.length ? html`<div class="muted text-xs">also asks for tokens in ${p.askOnly.join(", ")}</div>` : ""}` },
    { label: "Role", filter: "choice", value: roleName, render: role },
    { label: "Keys", align: "right", value: (p) => p.keys, render: (p) => html`<span class="tnum">${p.keys}</span>` },
    { label: "Accounts", align: "right", value: (p) => p.accounts, render: (p) => html`<span class="tnum">${p.accounts}</span>` },
  ], rows: PEOPLE, empty: emptyState({ icon: "users", title: "Nobody here yet", body: "Add people to start." }) }) })}
  ${keysPanel()}`;
}

// Add people: one person with a temporary password, or an invite link for many. Both pick the home group.
const signInAgain = (url) => html`<div class="mt-3">${alert({ tone: "warn", title: "Sign in again first", body: html`This needs a sign-in from the last 15 minutes. ${button({ label: "Sign in again", size: "sm", action: "signInAgain", attrs: `data-url="${url}"` })}` })}</div>`;
const addDialog = () => {
  const a = A.add, foot = (primary) => html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${primary}`;
  const groupSel = html`<select class="select" id="ad-group" data-change="addField" data-k="group">${GROUPS.map((g) => html`<option value="${g.name}" ${g.name === a.group ? "selected" : ""}>${g.name}</option>`)}</select>`;
  const host = ME.web.replace(/^https?:\/\//, "");
  if (a.done === "user") return modal({ title: `${a.name} was added to ${a.group}`, body: html`
    <p class="text-sm">Send ${a.name.split(" ")[0]} the email and this temporary password. At the first sign-in they choose their own password.</p>
    ${kv([["Email", a.email], ["Sign in at", host]])}
    <div class="copyable copy-wrap mt-3"><code tabindex="0" class="secret">${a.secret}</code>${button({ label: "Copy", size: "sm", action: "addCopy", attrs: `data-copy="${a.secret}"` })}</div>
    <p class="muted text-sm mt-2">Shown once. If it gets lost, open ${a.name.split(" ")[0]} in People and set a new one.</p>`,
    foot: button({ label: "Done", variant: "primary", action: "close-overlay" }) });
  if (a.done === "link") return modal({ title: `Invite link for ${a.group}`, body: html`
    <p class="text-sm">Anyone with this link can make an account and join ${a.group} until it expires${a.uses ? ` or ${count(a.uses, "person has", "people have")} used it` : ""}.</p>
    <div class="copyable copy-wrap mt-3"><code tabindex="0" class="secret">${a.secret}</code>${button({ label: "Copy", size: "sm", action: "addCopy", attrs: `data-copy="${a.secret}"` })}</div>
    <p class="muted text-sm mt-2">Shown once. If it leaks, revoke it on the group's page and make a new one.</p>`,
    foot: button({ label: "Done", variant: "primary", action: "close-overlay" }) });
  const how = html`<div class="choice-2" role="radiogroup" aria-label="How to add">${[["user", "One person", "Email and a temporary password. They can sign in right away."], ["link", "Invite link", "One link for many people. Each makes their own account."]].map(([v, t, d]) => html`
    <label class="radio-card"><input type="radio" name="ad-how" value="${v}" data-change="addHow" ${a.how === v ? "checked" : ""}><span class="stack gap-1"><b>${t}</b><small class="muted text-sm">${d}</small></span></label>`)}</div>`;
  const body = a.how === "user" ? html`
      ${field({ id: "ad-name", label: "Name", error: a.nameErr, control: input({ id: "ad-name", value: a.name, invalid: !!a.nameErr, attrs: 'data-input="addField" data-k="name" autocomplete="off"' }) })}
      ${field({ id: "ad-email", label: "Email", error: a.error, control: input({ id: "ad-email", type: "email", value: a.email, invalid: !!a.error, attrs: 'data-input="addField" data-k="email" autocomplete="off"' }) })}
      ${field({ id: "ad-group", label: "Home group", control: groupSel })}
      <label class="check-inline"><input type="checkbox" data-change="addField" data-k="ga" ${a.ga ? "checked" : ""}> Group admin of ${a.group}</label>
      ${a.signIn ? signInAgain(a.signIn) : ""}`
    : html`
      ${field({ id: "ad-group", label: "Joins group", control: groupSel })}
      ${field({ id: "ad-days", label: "Expires after", hint: `Your settings allow at most ${INVITE.maxDays} ${INVITE.maxDays === 1 ? "day" : "days"}.`, control: html`<select class="select" id="ad-days" data-change="addField" data-k="days">${inviteDays().map(([v, t]) => html`<option value="${v}" ${v === a.days ? "selected" : ""}>${t}</option>`)}</select>` })}
      ${field({ id: "ad-uses", label: "How many people can use it", control: html`<select class="select" id="ad-uses" data-change="addField" data-k="uses">${INVITE_USES.map(([v, t]) => html`<option value="${v}" ${v === String(a.uses ?? "") ? "selected" : ""}>${t}</option>`)}</select>` })}
      ${a.error ? alert({ tone: "danger", body: a.error }) : ""}`;
  return modal({ title: "Add people", body: html`<div class="stack">${how}${body}</div>`,
    foot: foot(button({ label: a.how === "user" ? "Add person" : "Create link", variant: "primary", action: "addSave", disabled: !!a.busy })) });
};

// One tag row for "Can also ask in" and "Roles": each value is a tag with a "-" button named "Remove <value>", and "+"
// opens a menu of the values still available. Arrow keys move in the menu, Escape closes it and returns to "+".
function tagSet({ id, pid, label, noun, menuLabel, rm, add, items, options, none, empty }) {
  const open = A.menu === `${pid}:${id}`, data = `data-id="${pid}"`;
  return html`<span class="tagset" role="group" aria-labelledby="${label}" data-tagset="${id}">${!items.length && empty ? html`<span class="text-sm">${empty}</span>` : ""}
    ${items.map((t) => html`<span class="tag">${t.label}${button({ icon: "minus", size: "sm", variant: "ghost", title: `Remove ${t.label}`, action: rm, attrs: `${data} data-v="${t.value}"` })}</span>`)}
    ${options.length ? html`<span class="ask-add">${button({ icon: "plus", size: "sm", label: `Add ${noun}`, action: "pdMenu", attrs: `${data} data-menu="${id}" aria-expanded="${String(open)}" aria-haspopup="menu"` })}
      ${open ? html`<span class="ask-menu" role="menu" aria-label="${menuLabel}">${options.map((o) => html`<button type="button" role="menuitem" class="ask-item" data-action="${add}" ${html([data])} data-v="${o.value}">${icon("plus", "icon-sm")}${o.label}</button>`)}</span>` : ""}</span>`
      : items.length ? "" : html`<span class="muted text-sm">${none}</span>`}</span>`;
}
// Realm admin covers group admin: a realm admin shows (and holds) only that role.
const roleLabel = (p, r) => (r === "admin" ? "Realm admin" : `Group admin of ${p.home}`);
const roleTags = (p) => (p.roles.includes("admin") ? ["admin"] : p.roles.filter((r) => r === "group-admin")).map((r) => ({ value: r, label: roleLabel(p, r) }));
const roleOptions = (p) => (p.roles.includes("admin") ? [] : ["admin", ...(p.home && !p.roles.includes("group-admin") ? ["group-admin"] : [])]).map((r) => ({ value: r, label: roleLabel(p, r) }));
const focusIn = (sel) => (document.querySelector(`#overlay-root ${sel}`) || document.querySelector("#overlay-root [role=dialog]"))?.focus();
// Escape closes an open tag menu before the drawer; Up/Down move between its items.
addEventListener("keydown", (e) => {
  if (!A.menu || !document.querySelector("#overlay-root .ask-menu")) return;
  const items = [...document.querySelectorAll("#overlay-root .ask-menu .ask-item")], i = items.indexOf(document.activeElement);
  if (e.key === "Escape") { e.stopImmediatePropagation(); e.preventDefault(); const [pid, id] = A.menu.split(":"); A.menu = null; refreshOverlay(personDrawer(pid)); focusIn(`[data-action="pdMenu"][data-menu="${id}"]`); }
  else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length]?.focus(); }
}, true);

// The person drawer reads the person's details from the server (keys, accounts, gifts) once it opens.
const personDrawer = (id) => () => {
  const p = person(id), d = A.detail?.id === id ? A.detail : null;
  const keys = d ? d.keys : [], accts = d ? d.accounts : [], gifts = d ? d.gifts : [];
  const activeAccts = accts.filter((a) => !["paused", "admin_disabled"].includes(a.status));
  const homeSel = html`<select class="select" id="pd-home" data-change="pdHome" data-id="${id}" aria-label="Home group">${p.home ? "" : html`<option value="" selected disabled>Choose a group</option>`}${GROUPS.map((g) => html`<option value="${g.name}" ${g.name === p.home ? "selected" : ""}>${g.name}</option>`)}</select>`;
  const rest = GROUPS.filter((g) => g.name !== p.home && !p.askOnly.includes(g.name));
  return drawer({ title: p.name, sub: `${p.email}${p.home ? ` · ${p.home}` : ""}${p.suspended ? " · suspended" : ""}`, body: html`
    ${A.pdErr ? alert({ tone: "danger", body: A.pdErr }) : ""}
    <h3 class="text-sm">Membership</h3>
    <div class="pd-rows">
      <div class="pd-row"><span>Home group</span>${homeSel}</div>
      <div class="pd-row"><span id="pd-ask-l">Can also ask in</span>${tagSet({ id: "ask", pid: id, label: "pd-ask-l", noun: "group", menuLabel: "Groups to ask in", rm: "pdAskRm", add: "pdAskAdd",
        items: p.askOnly.map((g) => ({ value: g, label: g })), options: rest.map((g) => ({ value: g.name, label: g.name })), none: "No other groups" })}</div>
      <div class="pd-row"><span id="pd-role-l">Roles</span>${tagSet({ id: "role", pid: id, label: "pd-role-l", noun: "role", menuLabel: "Roles to give", rm: "pdRoleRm", add: "pdRoleAdd",
        items: roleTags(p), options: roleOptions(p), empty: "Member" })}</div>
      ${A.roleErr === id ? html`<p class="error-text pd-err" role="alert">${icon("alert-circle", "icon-sm")}Appoint another realm admin first.</p>` : ""}
    </div>
    <h3 class="text-sm">Keys</h3>${keys.length ? html`<ul class="plain-list">${keys.map((k) => html`<li><span class="cell-main"><span>${k.name}</span><small>last used ${k.last_used_at ? new Date(k.last_used_at).toLocaleString() : "never"}</small></span>${k.status === "active" ? quiet("Active") : badge("Suspended", "warn")}</li>`)}</ul>` : html`<p class="muted text-sm">${d ? "No keys." : "Loading…"}</p>`}
    <h3 class="text-sm">Accounts</h3>${accts.length ? html`<ul class="plain-list">${accts.map((a) => html`<li><span class="cell-main"><span>${a.label}</span><small>${PROVIDERS[a.provider]?.name || a.provider}</small></span>${accountStatus(a)}</li>`)}</ul>` : html`<p class="muted text-sm">${d ? "No accounts." : "Loading…"}</p>`}
    <h3 class="text-sm">Gifts</h3>${gifts.length ? html`<ul class="plain-list">${gifts.map((g) => html`<li><span>${g.direction === "gives" ? `${p.name} gives ${g.other}` : `${g.other} gives ${p.name}`} ${g.unit === "usd" ? `$${g.amount}` : `${g.amount}%`} of ${g.account}</span></li>`)}</ul>` : html`<p class="muted text-sm">No gifts.</p>`}
    <h3 class="text-sm">Sign-in</h3>${A.pw?.id === id ? html`<p class="text-sm">New temporary password for ${p.name.split(" ")[0]}. Their old password stops working; at the next sign-in they choose their own.</p>
      <div class="copyable copy-wrap mt-2"><code tabindex="0" class="secret">${A.pw.secret}</code>${button({ label: "Copy", size: "sm", action: "addCopy", attrs: `data-copy="${A.pw.secret}"` })}</div><p class="muted text-xs mt-2">Shown once.</p>`
      : html`<div class="row-between"><span class="muted text-sm">Forgot their password, or never got the first one?</span>${button({ label: "Set a temporary password", size: "sm", action: "pdTempPw", attrs: `data-id="${id}"` })}</div>`}
      ${p.roles.includes("admin") ? "" : A.noKeys === id ? html`<p class="text-sm mt-3" role="status">Passkeys removed. ${p.name.split(" ")[0]} is signed out everywhere and signs in with their password.</p>`
      : html`<div class="row-between mt-3"><span class="muted text-sm">Lost a device with their passkey?</span>${button({ label: "Remove passkeys", size: "sm", action: "pdPasskeys", attrs: `data-id="${id}"` })}</div>`}
      ${A.pwSignIn === id ? signInAgain(A.pwUrl) : ""}`,
    foot: html`${p.suspended ? button({ label: "Restore access", variant: "primary", action: "pdRestore", attrs: `data-id="${id}"` }) : button({ label: "Suspend", variant: "danger", action: "pdSuspend", attrs: `data-id="${id}"` })}
      ${keys.length ? button({ label: `Revoke all keys (${keys.length})`, action: "personRevoke", attrs: `data-id="${id}"` }) : ""}
      ${activeAccts.length ? button({ label: `Pause all accounts (${activeAccts.length})`, action: "personPause", attrs: `data-id="${id}"` }) : ""}` });
};
async function loadDetail(id) {
  try { A.detail = { id, ...(await api.person(id)) }; } catch (e) { A.pdErr = message(e); }
}
/** A drawer edit: call, refresh the people and this person, redraw in place (no animation, no notification). */
async function drawerEdit(id, fn) {
  A.pdErr = "";
  const r = await act(fn, "people");
  if (r?.error) A.pdErr = r.error;
  await loadDetail(id);
  refreshOverlay(personDrawer(id));
}

const confirmChange = (title, effects, okLabel, okAction, attrs, danger) => openOverlay(() => modal({ title, body: html`<p>This takes effect at once:</p><ul class="effects">${effects.map((e) => html`<li>${e}</li>`)}</ul>`,
  foot: html`${button({ label: "Cancel", variant: "ghost", action: "pdCancel", attrs })}${button({ label: okLabel, variant: danger ? "danger" : "primary", action: okAction, attrs })}` }));
const v = (k, one, many) => (k === 1 ? one : many);

// ---------------------------------------------------------------- Operations: Requests
/** On the Health page, under the checks. */
function requestsPanel() {
  return html`<div class="mt-6"></div><h2 class="set-title">Requests in the last 7 days</h2><p class="summary-line mt-2 mb-4"><b>${REQUEST_COUNTS.moved}</b> moved to another account · <b>${REQUEST_COUNTS.refused}</b> refused with a retry time · <span class="summary-ok">${icon("circle-check", "icon-sm")}<b>${REQUEST_COUNTS.lost}</b> lost without an answer</span></p>
  ${panel({ flush: true, body: table({ caption: "Requests", columns: [
    { label: "When", filter: "date", value: (r) => r.at, render: (r) => html`<span class="nowrap text-sm">${r.t}</span>` },
    { label: "Person", render: (r) => html`<div class="cell-main"><span>${r.who}</span><small>${r.group}</small></div>` },
    { label: "What happened", render: (r) => html`<div class="cell-main"><span>${r.what}</span><small>${r.model}${r.account ? ` · ${r.account}` : ""}</small></div>` },
    { label: "Result", filter: "choice", value: (r) => (r.kind === "refused" ? "Refused" : "Moved"), render: (r) => (r.kind === "refused" ? badge("Refused", "warn", "circle-x") : quiet("Moved")) },
  ], rows: REQUESTS, empty: emptyState({ icon: "circle-check", title: "Nothing moved or refused", body: "In the last 7 days every request was served by its first choice." }) }) })}`;
}

// ---------------------------------------------------------------- Operations: Health
export function healthPage() {
  const list = [...CHECKS].sort((a, b) => a.ok - b.ok);
  const issues = list.filter((c) => !c.ok).length;
  const details = (c) => c.refused ? (REFUSED.length ? table({ caption: "Refused LiteLLM writes", columns: [
      { label: "When", filter: "date", value: (r) => r.at, render: (r) => html`<span class="nowrap text-sm">${r.t}</span>` },
      { label: "Admin", render: (r) => r.who },
      { label: "LiteLLM page", render: (r) => r.page },
      { label: "Request", render: (r) => html`<span class="mono-id nowrap">${r.method} ${r.path}</span>` },
    ], rows: REFUSED }) : html`<p class="muted text-sm">None in the last 24 hours.</p>`)
    : c.versions ? kv(VERSIONS.map((x) => [x.name, x.v]))
    : c.router ? (ROUTER_SETTINGS.length ? kv(ROUTER_SETTINGS) : kv(c.diag))
    : kv(c.diag);
  if (!list.length) return html`${head("Health", "The first checks run within 30 seconds.")}${emptyState({ icon: "activity", title: "No results yet", body: "Reload in a moment." })}`;
  const item = (c) => html`<li><details class="check" ${c.ok ? "" : "open"}>
    <summary><span class="check-name">${c.name}</span><span class="check-line muted text-sm">${c.ok ? c.line : `Issue: ${c.line}`}</span>
      ${c.ok ? quiet("Healthy") : badge("Issue", "warn", "alert-triangle")}${icon("chevron-down", "icon-sm check-chev")}</summary>
    <div class="check-body">${details(c)}</div></details></li>`;
  const bad = list.filter((c) => !c.ok), good = list.filter((c) => c.ok);
  return html`${head("Health", `${issues ? `${issues} ${issues === 1 ? "check needs" : "checks need"} attention.` : "Everything is working."} Checks run every 30 seconds; open one for its details.`)}
  ${bad.length ? html`<ul class="checks" aria-label="Checks that need attention">${bad.map(item)}</ul>` : ""}
  <details class="checks-ok" ${bad.length ? "" : "open"}><summary>${quiet(`${count(good.length, "check")} healthy`)}${icon("chevron-down", "icon-sm check-chev")}</summary>
    <ul class="checks" aria-label="Healthy checks">${good.map(item)}</ul></details>
  <p class="muted text-sm panel-note">Details show status codes and times only. Error texts stay in the server log under the correlation id.</p>
  ${requestsPanel()}`;
}

// ---------------------------------------------------------------- actions
const HOME_EFFECTS = (p, to, imp) => {
  if (!p.home) return [`${p.name} gets access to ${to}: keys, accounts and the group's spare tokens`];
  const what = [imp.keys ? count(imp.keys, "key") : "", ...imp.accounts].filter(Boolean);
  return [`${what.length ? `${what.join(", ")} move` : "Nothing moves"} to ${to}`, `${imp.gifts ? `${count(imp.gifts, "gift")} and open asks end` : "open asks end"}`, ...(p.roles.includes("group-admin") ? [`they stop being group admin of ${p.home}`] : [])];
};
export const adminActions = {
  pdHome: async (el) => { const p = person(el.dataset.id), to = el.value; A.pd = { id: p.id, to };
    let imp; try { imp = await api.homeImpact(p.id, gid(to)); } catch (e) { A.pdErr = message(e); return refreshOverlay(personDrawer(p.id)); }
    confirmChange(p.home ? `Move ${p.name} to ${to}?` : `Add ${p.name} to ${to}?`, HOME_EFFECTS(p, to, imp), p.home ? "Move" : "Add", "pdHomeOk", `data-id="${p.id}"`, false); },
  pdHomeOk: async (el) => { const id = el.dataset.id, to = A.pd.to; A.pd = null; await drawerEdit(id, () => api.setHome(id, gid(to))); },
  pdCancel: (el) => { A.pd = null; refreshOverlay(personDrawer(el.dataset.id)); },
  pdMenu: (el) => { A.roleErr = null; const key = `${el.dataset.id}:${el.dataset.menu}`; A.menu = A.menu === key ? null : key; refreshOverlay(personDrawer(el.dataset.id));
    if (A.menu) document.querySelector("#overlay-root .ask-menu .ask-item")?.focus(); },
  pdAskAdd: async (el) => { const id = el.dataset.id, g = el.dataset.v; A.menu = null;
    await drawerEdit(id, () => api.addAsk(id, gid(g)));
    focusIn('[data-action="pdMenu"][data-menu="ask"]'); },
  pdAskRm: async (el) => { const id = el.dataset.id, g = el.dataset.v;
    await drawerEdit(id, () => api.removeAsk(id, gid(g)));
    focusIn('[data-action="pdMenu"][data-menu="ask"]'); },
  // A realm admin covers group admin: granting it drops the group-admin role the person held.
  pdRoleAdd: async (el) => { const id = el.dataset.id, role = el.dataset.v, p = person(id); A.menu = null; A.roleErr = null;
    await drawerEdit(id, async () => { const r = await api.grant(id, role); if (role === "admin" && p.roles.includes("group-admin")) await api.revokeRole(id, "group-admin"); return r; });
    focusIn('[data-action="pdRoleRm"]'); },
  pdRoleRm: async (el) => { const id = el.dataset.id, role = el.dataset.v;
    if (role === "admin" && PEOPLE.filter((x) => x.roles.includes("admin")).length === 1) { A.roleErr = id; refreshOverlay(personDrawer(id)); return focusIn('[data-action="pdRoleRm"]'); }
    await drawerEdit(id, () => api.revokeRole(id, role));
    focusIn('[data-action="pdMenu"][data-menu="role"]'); },
  pdSuspend: (el) => { const p = person(el.dataset.id), d = A.detail?.id === p.id ? A.detail : { keys: [], accounts: [] };
    confirmChange(`Suspend ${p.name}?`, [`${count(d.keys.length, "key")} ${v(d.keys.length, "stops", "stop")} working within a minute`, `${count(d.accounts.length, "account")} ${v(d.accounts.length, "pauses", "pause")} and gifts end`, "web and desktop sessions are signed out", "they can still sign in and see \"Your access is suspended\""], "Suspend", "pdSuspendOk", `data-id="${p.id}"`, true); },
  pdSuspendOk: async (el) => { const id = el.dataset.id; await drawerEdit(id, () => api.suspend(id)); },
  pdRestore: async (el) => { const id = el.dataset.id; await drawerEdit(id, () => api.restore(id)); },
  addOpen: () => { A.add = { how: "user", name: "", email: "", group: S.grp.sel || GROUPS[0]?.name, ga: false, days: inviteDays().find(([x]) => x === "7")?.[0] || inviteDays().at(-1)?.[0], uses: 10, error: "" }; openOverlay(addDialog); },
  addHow: (el) => { A.add.how = el.value; A.add.error = ""; refreshOverlay(addDialog); },
  addField: (el) => { const k = el.dataset.k; A.add[k] = el.type === "checkbox" ? el.checked : k === "uses" ? (el.value ? Number(el.value) : null) : el.value;
    if (el.tagName === "SELECT" || el.type === "checkbox") refreshOverlay(addDialog); },
  addSave: async () => { const a = A.add;
    if (a.how === "user") {
      const email = a.email.trim().toLowerCase();
      a.nameErr = a.name.trim() ? "" : "Enter their name.";
      a.error = !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email) ? "Enter an email like name@company.com." : PEOPLE.some((p) => p.email.toLowerCase() === email) ? "Someone with this email is already in KeyConnect." : "";
      if (a.nameErr || a.error) { refreshOverlay(addDialog); document.getElementById(a.nameErr ? "ad-name" : "ad-email")?.focus(); return; }
      a.name = a.name.trim(); a.email = email; a.busy = true; refreshOverlay(addDialog);
      const r = await act(() => api.addPerson({ name: a.name, email, home_group_id: gid(a.group), group_admin: !!a.ga }), "people");
      a.busy = false;
      if (r?.error) { a.error = r.signIn ? "" : r.error; a.signIn = r.signIn || ""; refreshOverlay(addDialog); return; }
      a.secret = r.temporary_password;
    } else {
      a.busy = true; refreshOverlay(addDialog);
      const r = await act(() => api.createLink(gid(a.group), lifetimeOf(a.days), a.uses ?? null), "groups");
      a.busy = false;
      if (r?.error) { a.error = r.error; refreshOverlay(addDialog); return; }
      a.secret = r.url;
    }
    a.done = a.how; refreshOverlay(addDialog); render(); },
  addCopy: async (el) => { try { await navigator.clipboard.writeText(el.dataset.copy || ""); toast("Copied."); } catch { toast("Could not copy.", "warn"); } },
  signInAgain: (el) => { window.top.location.href = el.dataset.url; },
  personOpen: async (el) => { const id = el.dataset.id; A.menu = null; A.roleErr = null; A.pw = null; A.pwSignIn = null; A.noKeys = null; A.pdErr = ""; A.detail = null;
    openOverlay(personDrawer(id)); await loadDetail(id); refreshOverlay(personDrawer(id)); },
  pdTempPw: async (el) => { const id = el.dataset.id; A.pdErr = "";
    const r = await act(() => api.tempPassword(id), null);
    if (r?.signIn) { A.pwSignIn = id; A.pwUrl = r.signIn; } else if (r?.error) A.pdErr = r.error; else A.pw = { id, secret: r.temporary_password };
    refreshOverlay(personDrawer(id)); document.querySelector("#overlay-root .secret")?.focus(); },
  pdPasskeys: (el) => { const p = person(el.dataset.id);
    confirmChange(`Remove ${p.name}'s passkeys?`, ["every passkey and authenticator app of theirs stops working", "they are signed out in every browser and desktop app", "they sign in with their password; if they have none, set a temporary one"], "Remove passkeys", "pdPasskeysOk", `data-id="${p.id}"`, true); },
  pdPasskeysOk: async (el) => { const id = el.dataset.id; A.pdErr = ""; A.pwSignIn = null;
    const r = await act(() => api.removePasskeys(id), null);
    if (r?.signIn) { A.pwSignIn = id; A.pwUrl = r.signIn; } else if (r?.error) A.pdErr = r.error; else A.noKeys = id;
    refreshOverlay(personDrawer(id)); },
  personRevoke: (el) => { const id = el.dataset.id, cnt = A.detail?.keys.length || 0; openOverlay(() => modal({ title: `Revoke all of ${person(id).name}'s keys?`,
    body: html`<p>${cnt === 1 ? "The key stops" : `All ${cnt} keys stop`} working at once on every server and can't be restored. ${person(id).name.split(" ")[0]} is notified and can create new keys after signing in again.</p>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: `Revoke ${count(cnt, "key")}`, variant: "danger", action: "personRevokeOk", attrs: `data-id="${id}"` })}` })); },
  personRevokeOk: async (el) => { const id = el.dataset.id; const r = await act(() => api.revokeKeys(id), "people"); closeOverlay();
    if (r?.error) return toast(r.error, "warn"); toast(`${count(r.revoked, "key")} revoked. ${person(id).name} is notified.`); },
  personPause: async (el) => { const id = el.dataset.id; const r = await act(() => api.pauseAccounts(id), "people"); closeOverlay();
    if (r?.error) return toast(r.error, "warn"); toast(`${count(r.paused, "account")} of ${person(id).name} ${r.paused === 1 ? "is" : "are"} paused for everyone.`); },
};
