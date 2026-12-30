// KeyConnect plugin UI (realm admins), rendered inside the LiteLLM admin site's plugin iframe (admin-plugin, design D7,
// D8, D16, D20, D21). Ported from the approved mock (mockups/admin-surfaces/js/plugin.js): same pages, markup and
// actions; data from /kc-plugin/api through store.js. LiteLLM posts {type: "litellm-auth", session_claim} to this frame;
// it is accepted only from the parent window on our own origin and exchanged for a plugin session.
import { html } from "../lib/html.js";
import { icon, button, badge, quiet, panel, table, field, input, modal, avatar, alert, emptyState, select, setSprite } from "../components/ui.js";
import { count } from "../lib/format.js";
import { mount, render, openOverlay, closeOverlay, toast, onRender } from "./kit.js";
import { mountAccounts } from "./accounts/index.jsx";
import { api, onSessionLost } from "./api.js";
import * as store from "./store.js";
import { S, act, reload, message } from "./ctx.js";
import { AUDIT, GROUPS, PEOPLE, RULES, TOKENS, INVITE_LINKS, INVITE, REALM_DEFAULT_ORDER, ME, person, gid } from "./store.js";
import { KEY_INFO, ALL_KEYS, orderSentence } from "./views.js";
import { pageActions } from "./pages.js";
import { peoplePage, healthPage, adminActions } from "./admin.js";
import { modelsPage, modelActions } from "./models.js";

setSprite("/kc-plugin/vendor/icons.svg");
// ---------------------------------------------------------------- auth via LiteLLM claim
async function boot(claim) {
  try {
    if (claim) {
      const me = await api.auth(claim);
      Object.assign(ME, { id: me.user_id, name: me.name });
      S.auth = { state: "ok", user: me.name };
    }
    const me = await api.me();
    Object.assign(ME, { id: me.user_id, name: me.name, web: me.web_origin || "" });
    if (S.auth.state !== "ok" && S.auth.state !== "standalone") S.auth = { state: "ok", user: me.name };
    await reload();
    S.ready = true;
  } catch (err) {
    S.auth = { state: "bad", reason: err.status === 403 ? "Not a KeyConnect admin" : "LiteLLM's sign-in could not be checked" };
  }
  render();
}
// plugin-boot.js (classic script, runs first) keeps a claim that arrives before this module loads; both apply the same
// check: only our parent window on our own origin (admin-plugin "Plugin accepts messages only from LiteLLM").
const claimOf = (e) => (e.source === window.parent && e.origin === location.origin && e.data?.type === "litellm-auth"
  && typeof e.data.session_claim === "string" ? e.data.session_claim : null);
window.addEventListener("message", (e) => { const c = claimOf(e); if (c) boot(c); });
onSessionLost(() => { if (window.parent !== window) location.reload(); }); // LiteLLM posts a fresh claim on load


// ---------------------------------------------------------------- the page in the frame (shell/shell.jsx)
const PAGES = () => ({ groups: groupsPage, models: modelsPage, people: peoplePage, pool: () => html`<div data-island="accounts"></div>`, health: healthPage, audit: auditPage });
const view = () => {
  if (S.auth.state === "bad") return emptyState({ icon: "lock", title: "Open KeyConnect from the LiteLLM admin site", body: S.auth.reason });
  if (!S.ready) return html`<p class="muted" role="status">Loading…</p>`;
  return html`${S.loadError ? alert({ tone: "warn", body: `Some data could not be loaded: ${S.loadError}` }) : ""}${PAGES()[S.tab]()}`;
};
// ---------------------------------------------------------------- Groups
const grpForm = () => { const f = S.grp.form; return modal({ title: f.mode === "new" ? "New group" : `Rename ${S.grp.sel}`, body: html`
  ${field({ id: "grp-name", label: "Group name", error: f.err, control: input({ id: "grp-name", value: f.name, invalid: !!f.err, attrs: 'data-input="grpName" autocomplete="off"' }) })}
  ${f.mode === "new" ? html`<p class="muted text-sm">It starts with the default limits and no members. Then appoint a group admin and share an invite link, or place people on the People page.</p>` : html`<p class="muted text-sm">Members, accounts, keys, gifts and usage history stay with the group.</p>`}`,
  foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: f.mode === "new" ? "Create group" : "Rename", variant: "primary", action: "grpSave" })}` }); };
const clone = (x) => JSON.parse(JSON.stringify(x));
const draft = () => S.grp.draft || (S.grp.draft = clone(RULES[S.grp.sel]));
const dropDraft = () => Object.assign(S.grp, { draft: null, saveErr: "", conflict: false });
const forSave = (d) => ({ ...d, spareOrder: d.spareOrder || REALM_DEFAULT_ORDER });

// A server set up from a file has groups but no people: the admin picks theirs instead of creating one.
const pickFirst = () => GROUPS.length > 0 && PEOPLE.some((p) => p.id === ME.id) && !PEOPLE.some((p) => p.home);
function firstPick() {
  return html`<div class="first-run">${panel({ body: html`<div class="stack pt-4">
    <div><h1>Welcome to KeyConnect</h1><p class="muted">One step before anyone can use it: choose your group. Then add people.</p></div>
    ${field({ id: "fr-group", label: "Your group", hint: "You can change it later on the People page.", error: S.first?.err, control: html`<select class="select" id="fr-group">${GROUPS.map((g) => html`<option value="${g.id}">${g.name}</option>`)}</select>` })}
    <div class="row">${button({ label: "Join group", variant: "primary", action: "firstJoin" })}</div></div>` })}</div>`;
}
function firstRun() {
  const f = S.first;
  return html`<div class="first-run">${panel({ body: html`<div class="stack pt-4">
    <div><h1>Welcome to KeyConnect</h1><p class="muted">One step before anyone can use it: create the first group. You join it, and then add people to it.</p></div>
    ${field({ id: "fr-name", label: "Group name", hint: "For example your team's name. You can rename it later.", error: f.err, control: input({ id: "fr-name", value: f.name, placeholder: "team", invalid: !!f.err, attrs: 'data-input="firstName" autocomplete="off"' }) })}
    <div class="row">${button({ label: "Create group", variant: "primary", action: "firstCreate" })}</div></div>` })}</div>`;
}

const DAY_CHOICES = [1, 7, 14, 30];
function groupsPage() {
  if (!GROUPS.length) return firstRun();
  if (pickFirst()) return firstPick();
  const name = S.grp.sel, d = draft(), saved = RULES[name];
  const dirty = JSON.stringify(d) !== JSON.stringify(saved);
  const members = PEOPLE.filter((p) => p.home === name);
  const askOnly = PEOPLE.filter((p) => p.askOnly.includes(name));
  const links = INVITE_LINKS.filter((l) => l.group === name);
  const admins = members.filter((p) => p.roles.includes("group-admin"));
  const pct = (from, to) => Array.from({ length: (to - from) / 5 + 1 }, (_, i) => from + i * 5);
  const sel = (key, opts, label, fmt = (v) => `${v}%`) => html`<select class="select" id="r-${key}" aria-label="${label}" data-change="rule" data-key="${key}">${opts.map((v) => html`<option value="${v}" ${v === d[key] ? "selected" : ""}>${fmt(v)}</option>`)}</select>`;
  const row = (label, hint, control) => html`<div class="set-row"><div><div class="set-label">${label}</div>${hint ? html`<div class="muted text-xs">${hint}</div>` : ""}</div><div>${control}</div></div>`;
  const order = d.spareOrder || REALM_DEFAULT_ORDER;
  const orderBad = order.filter((e) => !d.sortKeys.includes(e.key));
  const keyLabel = (k) => (k === "owner" ? "Try first" : KEY_INFO[k].label);
  const more = S.grp.more || orderBad.length > 0;
  const roleOf = (p) => (p.roles.includes("admin") ? quiet("Realm admin", false)
    : html`<select class="select" id="role-${p.id}" aria-label="Role of ${p.name}" data-change="groupRole" data-id="${p.id}">${[["member", "Member"], ["group-admin", "Group admin"]].map(([v, l]) => html`<option value="${v}" ${(v === "group-admin") === p.roles.includes("group-admin") ? "selected" : ""}>${l}</option>`)}</select>`);
  const roleText = (p) => (p.home !== name ? "Guest" : p.roles.includes("admin") ? "Realm admin" : p.roles.includes("group-admin") ? "Group admin" : "Member");
  const people = table({ caption: "Members of the group", rows: [...members, ...askOnly], columns: [
    { label: "Name", value: (p) => `${p.name} ${p.email}`, render: (p) => html`<div class="row">${avatar(p.name, true)}<span class="cell-main"><span>${p.name}</span><small>${p.home === name ? p.email : `From ${p.home}. Can only ask for tokens here.`}</small></span></div>` },
    { label: "Role", filter: "choice", value: roleText, render: (p) => (p.home === name ? roleOf(p) : quiet("Guest", false)) }] });
  return html`<div class="grp-page"><div class="page-head"><div><h1>Groups</h1><p>Who is in each group, and how much they can share.</p></div></div>
  <div class="grp-tabs"><div class="grp-tablist" role="tablist" aria-label="Groups">${GROUPS.map((g) => html`<button class="tab" role="tab" aria-selected="${String(g.name === name)}" data-action="pickGroup" data-value="${g.name}">${g.name}</button>`)}</div>
    ${button({ icon: "plus", size: "sm", variant: "ghost", title: "New group", action: "grpNew", attrs: "data-grp-add" })}</div>
  <div class="grp-detail">
  <div class="grp-head"><div class="grp-title"><h2>${name}</h2></div>
    <div class="grp-actions">${button({ label: "Rename", size: "sm", variant: "ghost", action: "grpRename" })}${button({ label: "Delete group", size: "sm", variant: "ghost-danger", action: "grpDelete" })}</div></div>
  <div class="settings"><section aria-labelledby="h-members"><h2 id="h-members" class="set-title">Members</h2>
      <p class="muted text-sm">${admins.length ? "A group admin invites people and decides whose tokens are used first." : "Nobody runs this group yet. Make one member its group admin."}</p>
      ${members.length + askOnly.length ? people : html`<p class="oe-empty mt-2">Nobody yet. Add people on the People page.</p>`}
      ${S.grp.adminErr ? html`<p class="field-error" role="alert">${S.grp.adminErr}</p>` : ""}
  </section></div>
  <div class="settings"><section aria-labelledby="h-bounds"><h2 id="h-bounds" class="set-title">Sharing limits</h2>
      <p class="muted text-sm">The most anyone in ${name} can share. Each owner decides how much, up to this.</p>
      ${row("Share of one account", "How much of an account others can use", sel("highestLimit", pct(10, 100), "Share of one account", (v) => `up to ${v}%`))}
      ${row("One gift", "What one person can give another", sel("biggestGift", pct(5, d.highestLimit), "One gift", (v) => `up to ${v}%`))}
      <div class="set-row grp-more"><button type="button" class="btn btn-ghost btn-sm" data-action="grpMore" aria-expanded="${String(!!more)}" aria-controls="grp-more">${icon(more ? "chevron-down" : "chevron-right", "icon-sm")}More rules</button></div>
      ${more ? html`<div id="grp-more">
      ${row("Share of a Claude account", "If Claude accounts need a lower limit", html`<select class="select" id="r-prov" aria-label="Share of a Claude account" data-change="ruleProv">${[["", "Same as above"], ...pct(10, d.highestLimit).map((v) => [v, `up to ${v}%`])].map(([v, l]) => html`<option value="${v}" ${String(v) === String(d.providerHighestLimit.anthropic ?? "") ? "selected" : ""}>${l}</option>`)}</select>`)}
      ${row("Reserve when sharing leftovers", "Near a reset, owners can share more than the limit. This much stays theirs", sel("leftoverMargin", pct(0, 50), "Reserve when sharing leftovers"))}
      ${row("Unanswered asks end after", "", sel("askExpiryDays", Array.from({ length: 30 }, (_, i) => i + 1), "Unanswered asks end after", (v) => count(v, "day")))}
      ${row("Members may use shared tokens before their own", "Off: their own accounts always come first", html`<label class="switch" for="r-spareMovable"><input type="checkbox" role="switch" id="r-spareMovable" data-change="ruleMovable" ${d.spareMovable !== false ? "checked" : ""}><span class="sr-only">Members may use shared tokens before their own</span></label>`)}
      <div class="grp-order"><div class="set-label">Whose tokens are used first</div>
      <p class="muted text-xs">Now: ${orderSentence(order)}. The group admin decides, using the sorting you allow here.</p>
      <fieldset class="chips mt-3"><legend class="sr-only">Sorting the group admin may use</legend>${ALL_KEYS.map((k) => html`<label class="chip-toggle" for="sk-${k}"><input type="checkbox" id="sk-${k}" data-change="sortKey" data-key="${k}" ${d.sortKeys.includes(k) ? "checked" : ""}><span>${keyLabel(k)}</span></label>`)}</fieldset>
      ${orderBad.length ? html`<div class="mt-3">${alert({ tone: "danger", title: "Can't save", body: html`The group's current order uses ${orderBad.map((e) => keyLabel(e.key)).join(", ")}. Keep it allowed, or reset the order to the default.` })}</div>` : ""}
      ${d.spareOrder ? html`<div class="mt-3">${button({ label: "Reset the group's order to the default", size: "sm", variant: "ghost", action: "resetGroupOrder" })}</div>` : ""}</div></div>` : ""}
  </section></div>
  <div class="settings"><section aria-labelledby="h-links"><h2 id="h-links" class="set-title">Invite links</h2>
      <p class="muted text-sm">Anyone who opens a working link can join ${name}.</p>
      ${links.length ? links.map((l) => html`<div class="set-row"><div class="cell-main"><span>${l.max === 1 ? "One person" : l.max ? `Up to ${count(l.max, "person", "people")}` : "Any number of people"}</span><small>by ${l.byName || person(l.by).name} · ${l.uses} joined${l.status === "live" ? ` · ends ${l.expires}` : ""}</small></div>
        ${l.status === "live" ? button({ label: "Revoke", size: "sm", variant: "ghost-danger", action: "linkRevokeAdmin", attrs: `data-id="${l.id}"` }) : quiet(l.status === "revoked" ? "Revoked" : "Ended", false)}</div>`) : html`<p class="oe-empty mt-2">No invite links.</p>`}
      ${row("A link works for", "Every group. Links made earlier keep their end date", html`<select class="select" id="r-linkmax" aria-label="A link works for" data-change="linkMax">${DAY_CHOICES.map((v) => html`<option value="${v}" ${v === INVITE.maxDays ? "selected" : ""}>up to ${v} ${v === 1 ? "day" : "days"}</option>`)}</select>`)}
  </section></div>
  ${dirty ? html`<div class="savebar" role="region" aria-label="Unsaved changes"><span class="dirty">${icon("alert-circle", "icon-sm")}Unsaved changes to ${name}</span>
    ${S.grp.saveErr ? html`<span class="field-error" role="alert">${S.grp.saveErr}</span>` : ""}
    <div class="row">${button({ label: S.grp.conflict ? "Reload" : "Discard", variant: "ghost", action: "discard" })}${button({ label: "Save", variant: "primary", action: "saveRules", disabled: orderBad.length > 0 || S.grp.conflict })}</div></div>` : ""}
  </div></div>`;
}

// ---------------------------------------------------------------- Audit log
const AGES = { today: 1, week: 7 };
function auditPage() {
  const f = S.audit;
  const sources = [...new Set([...AUDIT.map((e) => e.source), "LiteLLM plugin", "web (group admin)", "litellm-admin"])];
  return html`<div class="page-head"><div><h1>Audit log</h1><p>Every change and refused attempt, newest first. Kept for one year and can't be edited.</p></div></div>
  <div class="toolbar-row">
    ${field({ id: "a-q", label: "Search", control: input({ id: "a-q", value: f.q, placeholder: "person, account or action", attrs: 'data-input="auditQ"' }) })}
    ${field({ id: "a-group", label: "Group", control: html`<select class="select" id="a-group" data-change="auditFilter" data-key="group">${[["all", "All groups"], ...GROUPS.map((g) => [g.name, g.name])].map(([v, l]) => html`<option value="${v}" ${v === f.group ? "selected" : ""}>${l}</option>`)}</select>` })}
    ${field({ id: "a-source", label: "Source", control: html`<select class="select" id="a-source" data-change="auditFilter" data-key="source">${[["all", "Any source"], ...sources.map((s) => [s, s])].map(([v, l]) => html`<option value="${v}" ${v === f.source ? "selected" : ""}>${l}</option>`)}</select>` })}
    ${field({ id: "a-when", label: "Time", control: html`<select class="select" id="a-when" data-change="auditFilter" data-key="when">${[["all", "Any time"], ["today", "Today"], ["week", "Last 7 days"]].map(([v, l]) => html`<option value="${v}" ${v === f.when ? "selected" : ""}>${l}</option>`)}</select>` })}
    ${field({ id: "a-outcome", label: "Outcome", control: html`<select class="select" id="a-outcome" data-change="auditFilter" data-key="outcome">${[["all", "Any outcome"], ["done", "Done"], ["refused", "Refused"]].map(([v, l]) => html`<option value="${v}" ${v === f.outcome ? "selected" : ""}>${l}</option>`)}</select>` })}
  </div>
  ${panel({ flush: true, body: table({ caption: "Audit events", columns: [
    { label: "When", filter: false, value: (e) => e.at, render: (e) => html`<span class="nowrap text-sm">${e.t}</span>` },
    { label: "Who", filter: false, render: (e) => html`<div class="cell-main"><span>${e.actor}</span><small>via ${e.source}</small></div>` },
    { label: "What", filter: false, render: (e) => html`<div class="cell-main"><span>${e.action}${e.outcome === "refused" ? html` ${badge("Refused", "danger", "circle-x")}` : ""}</span><small>${e.subject}${e.group ? ` · ${e.group}` : ""}</small></div>` },
    { label: "Change", filter: false, render: (e) => html`<span class="change">${e.before ? html`<span class="b">${e.before}</span>` : ""}<span class="a">${e.before ? icon("arrow-right", "icon-sm") : ""}${e.after || (e.before ? "removed" : "")}</span></span>` },
  ], rows: AUDIT, empty: f.q || ["group", "source", "when", "outcome"].some((k) => f[k] !== "all") ? emptyState({ icon: "history", title: "No events match", body: "Widen the filters." }) : emptyState({ icon: "history", title: "Nothing yet", body: "Changes show up here." }) }) })}`;
}
function auditParams() {
  const f = S.audit, since = AGES[f.when] ? new Date(Date.now() - AGES[f.when] * 86400000).toISOString() : "";
  return { group: f.group === "all" ? "" : gid(f.group), source: f.source === "all" ? "" : f.source, outcome: f.outcome === "all" ? "" : f.outcome, q: f.q, since };
}
let auditTimer = null;
const reloadAudit = () => { clearTimeout(auditTimer); auditTimer = setTimeout(async () => { await store.loadAudit(auditParams()).catch(() => {}); render(); }, 250); };

// ---------------------------------------------------------------- actions
const NAME_RX = /^[a-z0-9][a-z0-9 -]{1,30}$/;
onRender(mountAccounts());
const firstDone = (group) => {
  S.grp.sel = group; S.grp.draft = null; S.first = null; S.tab = "people"; history.replaceState(null, "", `${location.search}#people`); render();
  document.querySelector('[data-action="addOpen"]')?.focus();
};
mount(view, {
  tab: (el) => { S.tab = el.dataset.value; if (el.dataset.group) { S.grp.sel = el.dataset.group; S.grp.draft = null; }
    history.replaceState(null, "", `${location.search}#${S.tab}`); render(); reload(S.tab).then(render);
    const to = el.dataset.focus && document.getElementById(el.dataset.focus);
    if (to) { to.scrollIntoView({ block: "start" }); to.setAttribute("tabindex", "-1"); to.focus({ preventScroll: true }); } else document.getElementById("main")?.scrollTo(0, 0); },
  linkRevokeAdmin: async (el) => { const l = INVITE_LINKS.find((x) => x.id === el.dataset.id); const r = await act(() => api.revokeLink(l.id), "groups");
    if (r?.error) return toast(r.error, "warn"); render(); toast(`${l.byName || person(l.by).name}'s link revoked. It stops working at once.`); },
  linkMax: async (el) => { const r = await act(() => api.setInviteMax(Number(el.value)), "groups"); if (r?.error) toast(r.error, "warn"); render(); },
  firstName: (el) => { S.first.name = el.value; },
  firstCreate: async () => { const n = (document.getElementById("fr-name")?.value || S.first.name).trim().toLowerCase();
    if (!NAME_RX.test(n)) { S.first.err = "Use 2 to 31 letters, digits, spaces or dashes."; S.first.name = n; render(); document.getElementById("fr-name")?.focus(); return; }
    const r = await act(() => api.createGroup(n, true), null);
    if (r?.error) { S.first = { name: n, err: r.error }; render(); return; }
    firstDone(n); },
  firstJoin: async () => { const g = GROUPS.find((x) => x.id === document.getElementById("fr-group").value);
    const r = await act(() => api.setHome(ME.id, g.id), null);
    if (r?.error) { S.first = { name: "", err: r.error }; render(); return; }
    firstDone(g.name); },
  grpNew: () => { S.grp.form = { mode: "new", name: "", err: "" }; openOverlay(grpForm); },
  grpRename: () => { S.grp.form = { mode: "rename", name: S.grp.sel, err: "" }; openOverlay(grpForm); },
  grpName: (el) => { S.grp.form.name = el.value.trim(); },
  grpSave: async () => { const f = S.grp.form, n = (document.getElementById("grp-name")?.value || "").trim().toLowerCase();
    if (!NAME_RX.test(n)) { f.err = "Use 2 to 31 letters, digits, spaces or dashes."; f.name = n; return openOverlay(grpForm); }
    if (GROUPS.some((g) => g.name === n && !(f.mode === "rename" && n === S.grp.sel))) { f.err = `A group named ${n} already exists.`; f.name = n; return openOverlay(grpForm); }
    const old = S.grp.sel;
    const r = await act(() => (f.mode === "new" ? api.createGroup(n) : api.renameGroup(gid(old), n)), "groups");
    if (r?.error) { f.err = r.error; f.name = n; return openOverlay(grpForm); }
    toast(f.mode === "new" ? `${n} created. Its LiteLLM team is ready.` : `${old} is now ${n}. Members, accounts and keys are unchanged.`);
    S.grp.sel = n; S.grp.draft = null; S.grp.form = null; closeOverlay(); },
  grpDelete: async () => { const n = S.grp.sel; let imp;
    try { imp = await api.groupImpact(gid(n)); } catch (e) { return toast(message(e), "warn"); }
    const ms = PEOPLE.filter((p) => p.home === n);
    openOverlay(() => modal({ title: `Delete ${n}?`, body: html`<p>This takes effect at once:</p><ul class="effects"><li>${imp.members} ${imp.members === 1 ? "member loses" : "members lose"} access and ${imp.members === 1 ? "their keys stop" : "their keys stop"} working${ms.length ? `: ${ms.map((p) => p.name).join(", ")}` : ""}</li><li>${imp.accounts} ${imp.accounts === 1 ? "account pauses" : "accounts pause"} and ${imp.accounts === 1 ? "its" : "their"} gifts end; owners are notified</li><li>usage history is kept</li></ul>`,
      foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: `Delete ${n}`, variant: "danger", action: "grpDeleteOk" })}` })); },
  grpDeleteOk: async () => { const n = S.grp.sel; const r = await act(() => api.deleteGroup(gid(n)), null);
    if (r?.error) return toast(r.error, "warn"); S.grp.sel = GROUPS[0]?.name || null; S.grp.draft = null; closeOverlay(); toast(`${n} deleted.`); },
  pickGroup: (el) => { S.grp.sel = el.dataset.value; dropDraft(); S.grp.adminErr = ""; render(); },
  rule: (el) => {
    const d = draft(); d[el.dataset.key] = Number(el.value);
    for (const k of ["defaultLimit", "biggestGift"]) d[k] = Math.min(d[k], d.highestLimit);
    for (const p of Object.keys(d.providerHighestLimit)) d.providerHighestLimit[p] = Math.min(d.providerHighestLimit[p], d.highestLimit);
    render();
  },
  ruleMovable: (el) => { draft().spareMovable = el.checked; render(); },
  ruleProv: (el) => { const d = draft(); if (el.value) d.providerHighestLimit.anthropic = Number(el.value); else delete d.providerHighestLimit.anthropic; render(); },
  sortKey: (el) => { S.grp.more = true; const d = draft(), k = el.dataset.key; d.sortKeys = el.checked ? [...d.sortKeys, k] : d.sortKeys.filter((x) => x !== k); render(); },
  discard: async () => { if (S.grp.conflict) await reload("groups"); // what the other admin saved
    dropDraft(); render(); },
  resetGroupOrder: () => { draft().spareOrder = null; render(); },
  saveRules: async () => {
    const name = S.grp.sel, d = draft(), id = gid(name);
    let clamps = [];
    try { clamps = (await api.previewRules(id, forSave(d))).clamps; } catch (e) { S.grp.saveErr = message(e); return render(); }
    S._commit = async () => {
      const resetOnly = !d.spareOrder && RULES[name].spareOrder;
      const r = await act(async () => { if (resetOnly) { const o = await api.resetOrder(id, TOKENS[name]); TOKENS[name] = o.token; } return api.saveRules(id, forSave(d), TOKENS[name]); }, "groups");
      if (r?.error) { S.grp.saveErr = r.error; S.grp.conflict = r.conflict; closeOverlay(); return; }
      dropDraft(); closeOverlay();
      toast(`Rules for ${name} saved.${clamps.length ? ` ${clamps.length} ${clamps.length === 1 ? "clamp" : "clamps"} applied and the people affected are notified.` : ""}`);
    };
    const spareLast = RULES[name].spareMovable !== false && d.spareMovable === false; // admin-plugin "Spare tokens movable switch"
    if (!clamps.length && !spareLast) return S._commit();
    const spareNote = spareLast ? html`<p>Every member of ${name} gets the group's spare tokens back at the end of their queue. Their other items keep their order.</p>` : "";
    openOverlay(() => modal({ title: clamps.length ? "Save and clamp?" : "Save the sharing limits?", body: html`${spareNote}${clamps.length ? html`<p>Lower bounds change these stored values at once. The people are notified and every clamp is audited.</p>
      <ul class="effects">${clamps.map((c) => html`<li>${c}</li>`)}</ul>` : ""}`,
      foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: clamps.length ? "Save and clamp" : "Save", variant: clamps.length ? "danger" : "primary", action: "commitRules" })}` }));
  },
  commitRules: () => S._commit(),
  grpMore: () => { S.grp.more = !S.grp.more; render(); document.querySelector('[data-action="grpMore"]')?.focus(); },
  groupRole: async (el) => { const p = person(el.dataset.id), up = el.value === "group-admin";
    const r = await act(() => (up ? api.appoint(gid(S.grp.sel), p.id) : api.unappoint(gid(S.grp.sel), p.id)), "groups"); S.grp.adminErr = r?.error || ""; render();
    if (!r?.error) toast(up ? `${p.name} is now group admin of ${S.grp.sel}.` : `${p.name} is no longer a group admin.`); },
  auditFilter: (el) => { S.audit[el.dataset.key] = el.value; reloadAudit(); },
  auditQ: (el) => { S.audit.q = el.value; reloadAudit(); },
  ...pageActions,
  ...adminActions,
  ...modelActions,
});

// Deep link: #people opens People (docs screenshots). LiteLLM itself loads the frame without a hash.
const MOVED = { keys: "people", requests: "health" }; // pages that became a part of another one
const fromHash = () => { const h = location.hash.slice(1), t = MOVED[h] || h; if (t && t !== S.tab && PAGES()[t]) { S.tab = t; render(); } };
addEventListener("hashchange", fromHash);
fromHash();
if (S.auth.state === "standalone") boot(null); // outside LiteLLM: only useful with an existing plugin session (tests)
else if (window.__kcClaim) boot(window.__kcClaim);
