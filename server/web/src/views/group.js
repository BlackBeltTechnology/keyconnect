// "My group" for group admins (web-frontend, group-administration; approved mock mockups/admin-surfaces/group.html):
// Members (members, invitations, Add person, invite links), Spare order (editor + live preview, design D15),
// Sharing (default limit + read-only bounds, accounts, gifts, asks) and Audit (in words). Quiet pages: an edit the
// page already shows gets no notification; a dialog that changes step updates in place (refreshOverlay).
import { html } from "../lib/html.js";
import { icon, button, badge, quiet, panel, table, field, input, modal, avatar, alert, kv, emptyState, errorState, skeletonPanels, copyButton } from "../components/ui.js";
import { api } from "../api/client.js";
import { state, render, openOverlay, closeOverlay, refreshOverlay, toast } from "../app.js";
import { orderEditor, orderActions, orderPreview, orderSentence, parts, KEY_INFO } from "./order-editor.js";

const LIFETIME_LABEL = { "1h": "1 hour", "1d": "1 day", "7d": "7 days", "14d": "14 days", "30d": "30 days" };
const usesLabel = (n) => (n == null ? "No limit" : n === 1 ? "1 person" : `${n} people`);
const fmtDate = (iso) => new Date(iso).toLocaleString("en-US", { weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false });
const fmtDay = (iso) => new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" });
const inDays = (iso) => { const d = Math.round((Date.parse(iso) - Date.now()) / 86_400_000); return d <= 0 ? "today" : d === 1 ? "in 1 day" : `in ${d} days`; };
const lastSeen = (iso) => { if (!iso) return "Not signed in yet"; const m = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 60000));
  return m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`; };
const first = (name) => (name || "").split(" ")[0];
const g = () => state.page.data;
const groupName = () => g()?.settings?.group?.name || state.me?.group?.name || "";
const loading = () => skeletonPanels(2);
const failed = () => errorState({});
const page = (fn) => () => (state.page.status === "loading" ? loading() : state.page.status === "error" ? failed() : fn());

// ------------------------------------------------------------------ members

export async function loadMembers(signal) {
  const [settings, members, links] = await Promise.all([api.group(signal), api.groupMembers(signal), api.inviteLinks(signal)]);
  return { settings, members, links };
}

const roleBadge = (m) => (m.role === "realm_admin" ? badge("Realm admin", "accent") : m.role === "group_admin" && m.kind === "home" ? badge("Group admin", "outline") : "");
const inviteStatus = (i) => html`<div class="cell-main">${{ pending: badge("Invited", "accent", "hourglass"), declined: badge("Declined", "", "circle-x"),
  expired: badge("Expired", "", "clock"), withdrawn: badge("Withdrawn", "", "circle-x") }[i.status]}${i.invite_again_at ? html`<small>Can invite again after 24 h</small>` : ""}</div>`;
const linkStatus = (l) => (l.status === "live" ? badge("Live", "ok", "link") : l.status === "revoked" ? badge("Revoked", "", "circle-x")
  : l.status === "used_up" ? badge("Used up", "", "users") : badge("Expired", "", "clock"));
const madeBy = (b) => (b.former ? "Made by a former group admin" : b.name);

export const membersView = page(() => {
  const { members, links } = g();
  const group = groupName();
  const invites = members.invites;
  return html`<div class="page-head"><div><h1>Members of ${group}</h1><p>Home members use ${group}'s accounts and spare tokens. Ask-only members belong to another group and can only ask and give. Only a realm admin can remove a home member.</p></div>
    <div class="row">${button({ label: "Add person", icon: "plus", variant: "primary", action: "ga-add" })}</div></div>
  ${panel({ flush: true, body: table({ caption: "Members", columns: [
    { label: "Name", render: (m) => html`<div class="row">${avatar(m.name, true)}<div class="cell-main"><span>${m.name}</span><small>${m.kind === "home" ? m.email || "" : `Can ask for tokens · member of ${m.home_group}`}</small></div></div>` },
    { label: "Role", render: roleBadge },
    { label: "Last active", render: (m) => html`<span class="text-sm muted">${lastSeen(m.last_active_at)}</span>` },
    { label: "Action", align: "right", render: (m) => (m.kind === "home"
      ? (m.user_id === state.me.user_id ? html`<span class="faint text-xs">You</span>` : "")
      : button({ label: "Remove", size: "sm", variant: "ghost-danger", action: "ga-remove", attrs: `data-id="${m.user_id}"` })) },
  ], rows: members.members }) })}
  <div class="mt-4"></div>${panel({ title: "Invitations", sub: "Existing users join only after they accept. Invites expire after 7 days.", flush: true, body: invites.length ? table({ caption: "Invitations", columns: [
    { label: "Person", render: (i) => html`<div class="cell-main"><span>${i.person}</span><small>${i.home_group ? `home: ${i.home_group}` : "joins as a home member"}</small></div>` },
    { label: "Status", render: inviteStatus },
    { label: "Sent", render: (i) => html`<div class="cell-main"><span class="cell-plain">${fmtDay(i.sent_at)}</span>${i.status === "pending" ? html`<small>expires ${inDays(i.expires_at)}</small>` : ""}${i.made_by.former ? html`<small>${madeBy(i.made_by)}</small>` : ""}</div>` },
    { label: "Action", align: "right", render: (i) => (i.status === "pending" ? button({ label: "Withdraw", size: "sm", variant: "ghost-danger", action: "ga-withdraw", attrs: `data-id="${i.id}"` }) : "") },
  ], rows: invites }) : emptyState({ icon: "users", title: "No open invitations", body: "Invite someone from another group to let them ask for tokens here." }) })}
  <div class="mt-4"></div>${panel({ title: "Invite links", sub: "Share one link in your team chat. Anyone with it can join until it expires or is used up.", flush: true,
    actions: button({ label: "New invite link", size: "sm", icon: "link", action: "ga-link-new" }),
    body: links.links.length ? table({ caption: "Invite links", columns: [
    { label: "Made by", render: (l) => html`<div class="cell-main"><span>${madeBy(l.made_by)}</span><small>${fmtDate(l.created_at)}</small></div>` },
    { label: "Status", render: linkStatus },
    { label: "Expires", render: (l) => html`<span class="text-sm">${l.status === "revoked" ? "revoked" : fmtDay(l.expires_at)}</span>` },
    { label: "Used", align: "right", render: (l) => html`<span class="tnum">${l.uses}${l.max_uses ? ` of ${l.max_uses}` : ""}</span>` },
    { label: "Action", align: "right", render: (l) => (l.status === "live" ? button({ label: "Revoke", size: "sm", variant: "ghost-danger", action: "ga-link-revoke", attrs: `data-id="${l.id}"` }) : "") },
  ], rows: links.links }) : emptyState({ icon: "link", title: "No invite links", body: "Create one to let people join without adding them one by one." }) })}`;
});

const foot = (primary) => html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${primary}`;
const addDialog = () => {
  const a = state.ui.add, group = groupName();
  if (a.step === "email") return modal({ title: "Add person", body: html`<p class="muted text-sm">Enter their work email. People already in another group join as ask-only members; everyone else gets an invite to join ${group}.</p>
    ${field({ id: "add-email", label: "Email", error: a.error, control: input({ id: "add-email", type: "email", value: a.email, invalid: !!a.error, attrs: 'autocomplete="off"' }) })}`,
    foot: foot(button({ label: "Continue", variant: "primary", action: "ga-lookup", disabled: a.busy })) });
  if (a.step === "invite") return modal({ title: `Invite ${a.person.name}?`, body: html`
    ${kv([["Email", a.email], ["Home group", a.person.home_group], [`Joins ${group} as`, "Ask-only member"]])}
    ${alert({ tone: "info", body: html`${first(a.person.name)} keeps ${a.person.home_group} as home group: keys, accounts and gifts stay there. In ${group} they can only ask and give. They join after they accept.` })}
    ${a.error ? html`<p class="field-error" role="alert">${a.error}</p>` : ""}`,
    foot: foot(button({ label: "Send invitation", variant: "primary", action: "ga-send-invite", disabled: a.busy })) });
  if (a.step === "new") return modal({ title: `Invite ${a.email} to ${group}?`, body: html`
    <p class="text-sm">They get an email with a join link. They sign up with this email (or sign in, if they already have an account), and join ${group} as their home group. The link works only for <b class="break-all">${a.email}</b> and lasts 7 days.</p>
    ${a.error ? html`<p class="field-error" role="alert">${a.error}</p>` : ""}`,
    foot: foot(button({ label: "Send invite", variant: "primary", action: "ga-send-email", disabled: a.busy })) });
  if (a.step === "sent") return modal({ title: `Invite sent to ${a.email}`, body: a.url
    ? html`<p>They join ${group} when they sign up with this email and open the link. You see them as "Invited" until then.</p>
      ${alert({ tone: "info", body: `Send this to ${a.email}. It works only for ${a.email}.` })}
      <div class="copyable copy-wrap mt-2"><code tabindex="0" class="secret">${a.url}</code>${copyButton({ text: a.url, label: "Copy", title: "Copy the join link" })}</div>
      <p class="muted text-sm mt-2">This is the only time the link is shown.</p>`
    : html`<p>${a.email} got an email with a join link. They join ${group} when they sign up with this email and open it. You see them as "Invited" until then.</p>`,
    foot: button({ label: "Done", variant: "primary", action: "close-overlay" }) });
  return "";
};

const linkDialog = () => {
  const l = state.ui.link, group = groupName(), links = g().links;
  if (l.url) return modal({ title: "Invite link created", body: html`
    <p class="text-sm">Anyone with this link can join ${group} until it expires${l.uses ? ` or ${usesLabel(l.uses)} ${l.uses === 1 ? "has" : "have"} used it` : ""}. People who already have an account join as ask-only members if they belong to another group; new people sign up and join ${group}.</p>
    <div class="copyable copy-wrap mt-3"><code tabindex="0" class="secret">${l.url}</code>${copyButton({ text: l.url, label: "Copy", title: "Copy the invite link" })}</div>
    <p class="muted text-sm mt-2">This is the only time the link is shown. If it leaks, revoke it and make a new one.</p>`,
    foot: button({ label: "Done", variant: "primary", action: "close-overlay" }) });
  const max = links.max_days;
  return modal({ title: `New invite link for ${group}`, body: html`<div class="stack">
    ${field({ id: "ln-days", label: "Expires after", hint: `Your admin allows at most ${max} ${max === 1 ? "day" : "days"}.`, control: html`<select class="select" id="ln-days" data-change="ga-link-days">${links.lifetimes.map((v) => html`<option value="${v}" ${v === l.days ? "selected" : ""}>${LIFETIME_LABEL[v]}</option>`)}</select>` })}
    ${field({ id: "ln-uses", label: "How many people can use it", control: html`<select class="select" id="ln-uses" data-change="ga-link-uses">${links.uses.map((v) => html`<option value="${v ?? ""}" ${v === l.uses ? "selected" : ""}>${usesLabel(v)}</option>`)}</select>` })}
    <p class="muted text-sm">People who join through a link become members, never group admins.</p>
    ${l.error ? html`<p class="field-error" role="alert">${l.error}</p>` : ""}</div>`,
    foot: foot(button({ label: "Create link", variant: "primary", action: "ga-link-create", disabled: l.busy })) });
};

const reloadMembers = async () => { try { state.page.data = { ...g(), ...(await loadMembers()) }; } catch { /* keep what is shown */ } render(); };

// ------------------------------------------------------------------ group accounts (D24, task 9.10)
// Owned by the group, used only through its spare tokens up to the limit; every group admin keeps them signed in.
// Each change saves on its own. Subscription logins: provider-terms warning, then a device code where the provider
// has one, else the sign-in link and "Paste the address you end up on" (the browser cannot catch the loopback).

export async function loadAccounts(signal) {
  const [settings, accounts, providers] = await Promise.all([api.group(signal), api.groupAccounts(signal), api.groupProviders(signal)]);
  return { settings, accounts, providers };
}

const NEEDS_SIGN_IN = new Set(["needs_login", "refresh_failing"]);
const LIMITS = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100];
const planLine = (a) => `${a.provider_name} · ${a.plan === "metered" || a.plan === "prepaid" ? "API key" : a.plan_name || "Subscription"}`;
const gaStatus = (a) => (NEEDS_SIGN_IN.has(a.status) ? badge("Needs sign-in", "warn", "alert-triangle")
  : a.status === "admin_disabled" || a.paused_by === "admin" ? badge("Paused by an admin", "", "player-pause")
  : a.status === "paused" ? badge("Paused", "", "player-pause") : quiet("Active"));
const limitCell = (a) => (a.limit_pct == null ? html`<span class="muted">on / off</span>`
  : html`<label class="sr-only" for="ga-limit-${a.id}">Limit for ${a.label}</label><select class="select select-sm" id="ga-limit-${a.id}" data-change="ga-acct-limit" data-id="${a.id}">${
    [...new Set([...LIMITS, a.limit_pct])].sort((x, y) => x - y).map((v) => html`<option value="${v}" ${v === a.limit_pct ? "selected" : ""}>${v}%</option>`)}</select>`);

export const accountsView = page(() => {
  const group = groupName();
  return html`<div class="page-head"><div><h1>Group accounts</h1><p>Accounts that belong to ${group}, not to one person. Only ${group}'s spare tokens use them, so anyone in ${group} can use them up to the limit. Every group admin of ${group} keeps them signed in.</p></div>
    <div class="row">${button({ label: "Connect account", icon: "plus", variant: "primary", action: "ga-acct-connect" })}</div></div>
  ${panel({ flush: true, body: table({ caption: "Group accounts", columns: [
    { label: "Account", render: (a) => html`<div class="cell-main"><span>${a.label}</span><small>${planLine(a)}</small></div>` },
    { label: "Status", render: gaStatus },
    { label: "Others stop at", align: "right", render: limitCell },
    { label: "Managed by", render: (a) => html`<span class="text-sm">${a.managed_by?.name || ""}</span>` },
    { label: "Action", align: "right", render: (a) => html`<div class="row gap-1 wrap ga-actions">
      ${NEEDS_SIGN_IN.has(a.status) ? button({ label: "Sign in again", size: "sm", variant: "primary", action: "ga-acct-relogin", attrs: `data-id="${a.id}"` }) : html`<span class="btn btn-sm ga-slot" aria-hidden="true">Sign in again</span>`}
      ${button({ label: "Rename", size: "sm", variant: "ghost", action: "ga-acct-rename", attrs: `data-id="${a.id}"` })}
      ${button({ label: a.status === "paused" ? "Resume" : "Pause", size: "sm", variant: "ghost", action: "ga-acct-pause", attrs: `data-id="${a.id}"` })}
      ${button({ label: "Disconnect", size: "sm", variant: "ghost-danger", action: "ga-acct-disconnect", attrs: `data-id="${a.id}"` })}</div>` },
  ], rows: g().accounts, empty: emptyState({ icon: "plug", title: "No group accounts", body: `Connect an API key or a subscription login that all of ${group} can use.` }) }) })}
  ${state.ui.gaError ? html`<p class="field-error mt-2" role="alert">${state.ui.gaError}</p>` : ""}
  <p class="faint text-sm mt-4">A group account needing a new sign-in tells every group admin of ${group}. The first one to sign in again fixes it for everyone; the group's other accounts keep working meanwhile.</p>`;
});

const prov = (id) => g().providers.find((p) => p.id === id);
const newTab = (href, label, size = "") => html`<a class="btn ${size ? `btn-${size}` : ""}" href="${href}" target="_blank" rel="noopener noreferrer">${icon("external-link", size === "sm" ? "icon-sm" : "")}<span>${label}</span></a>`;
const NO_LINK = html`<span class="field-error" role="alert">The provider sent no safe sign-in page. Cancel and try again later.</span>`;
const gaDialog = () => {
  const c = state.ui.ga, group = groupName(), p = prov(c.provider) || { name: c.providerName, fields: [] };
  const err = c.error ? html`<p class="field-error" role="alert">${c.error}</p>` : "";
  if (c.step === "pick") return modal({ title: `Connect an account for ${group}`, body: html`<div class="stack">
    ${field({ id: "ga-provider", label: "Provider", control: html`<select class="select" id="ga-provider" data-change="ga-acct-provider">${g().providers.map((x) => html`<option value="${x.id}" ${x.id === c.provider ? "selected" : ""}>${x.name} (${x.subscription ? "subscription login" : "API key"})</option>`)}</select>` })}
    ${field({ id: "ga-name", label: "Name", hint: "What members see, for example Team OpenAI key.", control: input({ id: "ga-name", value: c.name || "" }) })}
    ${p.subscription ? "" : p.fields.map((f) => field({ id: `ga-f-${f.name}`, label: f.label, hint: f.hint || "", error: f.name === "api_key" ? c.error : null,
      control: input({ id: `ga-f-${f.name}`, type: f.kind === "secret" ? "password" : "text", invalid: f.name === "api_key" && !!c.error, attrs: 'autocomplete="off"' }) }))}
    ${!p.subscription && p.needs_weekly_budget ? field({ id: "ga-budget", label: "Weekly budget in dollars", control: input({ id: "ga-budget", type: "number", attrs: 'min="1" max="100000"' }) }) : ""}
    ${p.subscription ? err : ""}</div>`,
    foot: foot(button({ label: p.subscription ? "Continue" : "Connect", variant: "primary", action: "ga-acct-next", disabled: c.busy })) });
  if (c.step === "start") return modal({ title: `Sign in to ${p.name}`, body: html`<p class="text-sm">${c.error ? "" : "Starting the sign-in…"}</p>${err}`,
    foot: button({ label: "Cancel", variant: "ghost", action: "close-overlay" }) });
  if (c.step === "terms") return modal({ title: `Use ${p.name} for all of ${group}?`, body: html`
    ${alert({ tone: "warn", body: `A personal plan used by a whole group may break ${p.name}'s terms and get the plan blocked.` })}
    <p class="text-sm mt-2">Only continue if your company's agreement with ${p.name} allows it.</p>${err}`,
    foot: foot(button({ label: "Continue", variant: "primary", action: "ga-acct-terms-ok", disabled: c.busy })) });
  if (c.step === "device") return modal({ title: `Sign in to ${p.name}`, body: html`
    <p class="text-sm">Open the sign-in page in a new tab and enter this code. This page updates when you are done.</p>
    <div class="copyable copy-wrap mt-2"><code tabindex="0" class="secret">${c.login.user_code}</code>${copyButton({ text: c.login.user_code, label: "Copy", title: "Copy the code" })}</div>
    <p class="mt-2">${c.login.verification_uri ? newTab(c.login.verification_uri, "Open the sign-in page") : NO_LINK}</p>${err}`,
    foot: button({ label: "Cancel", variant: "ghost", action: "close-overlay" }) });
  if (c.step === "paste") return modal({ title: `Sign in to ${p.name}`, body: html`
    <ol class="stack text-sm"><li>${c.login.authorize_url ? html`${newTab(c.login.authorize_url, "Open the sign-in page", "sm")} It opens in a new tab.` : NO_LINK}</li>
      <li>After you sign in, the browser shows an address that does not load. Copy it from the address bar.</li></ol>
    ${field({ id: "ga-url", label: "Paste the address you end up on", error: c.error, control: input({ id: "ga-url", invalid: !!c.error, attrs: 'autocomplete="off" placeholder="http://localhost/callback?code=…"' }) })}`,
    foot: foot(button({ label: "Connect", variant: "primary", action: "ga-acct-paste", disabled: c.busy })) });
  if (c.step === "done") return modal({ title: c.relogin ? `${c.name} is signed in again` : `${c.name} is connected`, body: html`<p>${group}'s spare tokens can use it now, up to ${c.relogin ? "its limit" : "100%"}.</p>`,
    foot: button({ label: "Done", variant: "primary", action: "close-overlay" }) });
  return "";
};

const reloadAccounts = async () => { try { g().accounts = await api.groupAccounts(); } catch { /* keep what is shown */ } render(); };
const openGa = (c) => { state.ui.ga = c; openOverlay(gaDialog, () => { c.closed = true; if (c.changed) reloadAccounts(); }); };
const loginDone = (c, st) => { c.step = "done"; c.name = st.account_label || c.name; c.changed = true; refreshOverlay(gaDialog); reloadAccounts(); };
const loginFailed = (c, st) => { c.error = st.message || "The sign-in did not finish. Start again."; refreshOverlay(gaDialog); };

async function startLogin(c, call) {
  c.busy = true; c.error = null; refreshOverlay(gaDialog);
  try { c.login = await call(); } catch (e) { c.busy = false; c.error = msg(e); refreshOverlay(gaDialog); return; }
  c.busy = false; c.step = c.login.kind === "device" ? "device" : "paste"; refreshOverlay(gaDialog);
  if (c.step === "device") pollLogin(c);
}

function pollLogin(c) {
  setTimeout(async () => {
    if (c.closed || state.ui.ga !== c || c.step !== "device") return;
    let st;
    try { st = await api.groupLoginStatus(c.login.login_id); } catch { pollLogin(c); return; }
    if (c.closed || state.ui.ga !== c) return;
    if (st.status === "done") loginDone(c, st);
    else if (st.status === "pending") pollLogin(c);
    else loginFailed(c, st);
  }, Math.max(1, c.login.interval_s || 5) * 1000);
}

const account = (id) => g().accounts.find((a) => a.id === id);
async function patchAccount(id, body) {
  try {
    const row = await api.groupAccountPatch(id, body);
    g().accounts = g().accounts.map((a) => (a.id === id ? row : a)); state.ui.gaError = null;
  } catch (e) { state.ui.gaError = msg(e, "Not saved. Try again."); }
  render();
}

const accountActions = {
  "ga-acct-connect": () => openGa({ step: "pick", provider: g().providers.find((p) => !p.subscription)?.id || g().providers[0]?.id }),
  "ga-acct-provider": (el) => { const c = state.ui.ga; c.provider = el.value; c.name = document.getElementById("ga-name").value; c.error = null; refreshOverlay(gaDialog); },
  "ga-acct-next": async () => {
    const c = state.ui.ga, p = prov(c.provider);
    c.name = document.getElementById("ga-name").value.trim() || (p.subscription ? `Team ${p.name}` : `Team ${p.name} key`);
    if (p.subscription) { c.step = "terms"; c.error = null; refreshOverlay(gaDialog); return; }
    const fields = Object.fromEntries(p.fields.map((f) => [f.name, document.getElementById(`ga-f-${f.name}`).value.trim()]));
    if (!fields.api_key) { c.error = "Paste the API key"; refreshOverlay(gaDialog); return; }
    const { api_key, ...rest } = fields;
    const budget = document.getElementById("ga-budget")?.value;
    c.busy = true; c.error = null; refreshOverlay(gaDialog);
    try {
      const a = await api.groupConnectKey({ provider_id: p.id, label: c.name, api_key, fields: rest, ...(budget ? { weekly_budget_usd: Number(budget) } : {}) });
      c.name = a.label; c.step = "done"; c.changed = true;
    } catch (e) { c.error = msg(e); }
    c.busy = false; refreshOverlay(gaDialog);
    if (c.changed) reloadAccounts();
  },
  "ga-acct-terms-ok": () => { const c = state.ui.ga; startLogin(c, () => api.groupLoginStart({ provider_id: c.provider, label: c.name, terms_confirmed: true })); },
  "ga-acct-paste": async () => {
    const c = state.ui.ga, url = document.getElementById("ga-url").value.trim();
    if (!url) { c.error = "Paste the whole address from the address bar"; refreshOverlay(gaDialog); return; }
    c.busy = true; c.error = null; refreshOverlay(gaDialog);
    let st;
    try { st = await api.groupLoginRedirect(c.login.login_id, url); } catch (e) { c.busy = false; c.error = msg(e); refreshOverlay(gaDialog); return; }
    c.busy = false;
    if (st.status === "done") loginDone(c, st); else loginFailed(c, st);
  },
  "ga-acct-relogin": (el) => {
    const a = account(el.dataset.id), c = { step: "start", provider: a.provider, providerName: a.provider_name, name: a.label, relogin: a.id };
    openGa(c);
    startLogin(c, () => api.groupRelogin(a.id));
  },
  "ga-acct-limit": (el) => patchAccount(el.dataset.id, { limit_pct: Number(el.value) }),
  "ga-acct-pause": (el) => patchAccount(el.dataset.id, { paused: account(el.dataset.id).status !== "paused" }),
  "ga-acct-rename": (el) => {
    const a = account(el.dataset.id);
    openOverlay(() => modal({ title: `Rename ${a.label}`, body: field({ id: "ga-rename", label: "Name", control: input({ id: "ga-rename", value: a.label }) }),
      foot: foot(button({ label: "Save name", variant: "primary", action: "ga-acct-rename-ok", attrs: `data-id="${a.id}"` })) }));
  },
  "ga-acct-rename-ok": async (el) => {
    const a = account(el.dataset.id), v = document.getElementById("ga-rename").value.trim();
    closeOverlay();
    if (v && v !== a.label) await patchAccount(a.id, { label: v });
  },
  "ga-acct-disconnect": (el) => {
    const a = account(el.dataset.id), group = groupName();
    openOverlay(() => modal({ title: `Disconnect ${a.label}?`, body: html`<p>${group}'s spare tokens stop using it now. Conversations on it move to another account.</p>`,
      foot: foot(button({ label: "Disconnect", variant: "danger", action: "ga-acct-disconnect-ok", attrs: `data-id="${a.id}"` })) }));
  },
  "ga-acct-disconnect-ok": async (el) => {
    const id = el.dataset.id;
    closeOverlay();
    try { await api.groupAccountDelete(id); g().accounts = g().accounts.filter((a) => a.id !== id); state.ui.gaError = null; } catch (e) { state.ui.gaError = msg(e, "Not disconnected. Try again."); }
    render();
  },
};

// ------------------------------------------------------------------ spare order

export async function loadOrder(signal) {
  const [settings, options] = await Promise.all([api.group(signal), api.previewOptions(signal)]);
  const saved = settings.rules.spareOrder || settings.default_order;
  state.ui.order = { order: structuredClone(saved), saved, ui: {}, pv: { user: options.people[0]?.user_id, model: options.models[0] }, result: null, error: null };
  return { settings, options };
}

let previewSeq = 0;
async function runPreview() {
  const o = state.ui.order, opts = g()?.options;
  if (!o || !opts?.models.length || !o.pv.user) return;
  const my = ++previewSeq;
  try {
    const r = await api.preview({ user_id: o.pv.user, model: o.pv.model, spareOrder: o.order });
    if (my === previewSeq) o.result = r;
  } catch (e) {
    if (my === previewSeq) o.result = { error: e.status === 400 ? "This order uses an option your group may not use." : "The preview is not available right now." };
  }
  if (my === previewSeq) render();
}

const dirty = () => JSON.stringify(state.ui.order.order) !== JSON.stringify(state.ui.order.saved);
export const orderView = page(() => {
  const o = state.ui.order, { settings, options } = g(), group = groupName();
  if (o.result === null && options.models.length) queueMicrotask(runPreview);
  const isDefault = JSON.stringify(o.order) === JSON.stringify(settings.default_order);
  const sub = o.error ? html`<span class="dirty">${icon("alert-circle", "icon-sm")}${o.error}</span>`
    : dirty() ? html`<span class="dirty">${icon("alert-circle", "icon-sm")}Not saved yet. The preview already uses it.</span>`
    : isDefault ? "The default order. Used for the next new conversation." : "Saved. Used for the next new conversation.";
  return html`<div class="page-head"><div><h1>Spare order</h1><p>When someone in ${group} has used their own accounts and gifts, KeyConnect lends them a member's account that still has room. This sets which one it tries first. It never lets anyone past an owner's limit.</p></div></div>
  <div class="cols-2-1">
    <div class="stack">
      ${panel({ title: "Order", sub, body: orderEditor({ get: () => o.order, ui: o.ui, allowed: settings.rules.sortKeys, people: options.people, prefix: "go" }),
        foot: html`<div class="row-between w-full">${button({ label: "Reset to default", variant: "ghost", action: "ga-order-reset", disabled: isDefault, title: "Expiring tokens first, nobody tried first" })}
          <div class="row">${button({ label: "Discard", variant: "ghost", action: "ga-order-discard", disabled: !dirty() })}${button({ label: "Save order", variant: "primary", action: "ga-order-save", disabled: !dirty() })}</div></div>` })}
    </div>
    <div class="stack">
      ${panel({ title: "Preview", sub: "With the order on the left, right now. Nothing is sent.", body: orderPreview({ result: o.result, options, pv: o.pv, group, prefix: "go" }) })}
    </div>
  </div>`;
});

const setOrder = (order) => { const o = state.ui.order; o.order = order; o.error = null; o.result = o.result && { ...o.result }; render(); runPreview(); };

// ------------------------------------------------------------------ sharing

export async function loadSharing(signal) {
  const [settings, sharing] = await Promise.all([api.group(signal), api.groupSharing(signal)]);
  return { settings, sharing };
}

const winLabel = { "5h": "5 h", "1d": "Day", "7d": "Week", "1mo": "Month" };
const windowsCell = (a) => (a.plan === "metered" || !a.windows.length ? html`<span class="muted text-xs">Pay per token</span>`
  : html`<div class="wins">${a.windows.map((w) => html`<div class="win"><span>${winLabel[w.window] || w.window}</span>
    <span class="track"><span class="fill ${w.used_pct != null && a.limit_pct != null && w.used_pct >= a.limit_pct ? "danger" : ""}" data-w="${w.used_pct ?? 0}"></span>${a.limit_pct != null ? html`<span class="lim" data-left="${a.limit_pct}"></span>` : ""}</span>
    <span class="tnum nowrap">${w.used_pct == null ? "Usage unknown" : `${Math.round(w.used_pct)}%`}${w.reset_at ? html`<span class="faint"> · resets ${fmtDay(w.reset_at)}</span>` : ""}</span></div>`)}</div>`);
const statusCell = (a) => (a.status === "active" ? quiet("Active") : a.status === "paused" || a.status === "admin_disabled" ? badge("Paused", "warn", "player-pause")
  : a.status === "needs_login" ? badge("Needs sign-in", "warn", "alert-triangle") : badge(a.status.replace("_", " "), "", "info-circle"));
const amount = (x) => (x.unit === "usd" ? `$${x.amount}/wk` : `${x.amount}%`);

export const sharingView = page(() => {
  const { settings, sharing } = g(), R = settings.rules, group = groupName();
  const locked = (label, v) => html`<div class="cell"><div class="muted text-xs">${label}</div><div class="v">${v}</div></div>`;
  const limits = Array.from({ length: Math.floor((R.highestLimit - 10) / 5) + 1 }, (_, i) => 10 + i * 5);
  const providers = Object.entries(R.providerHighestLimit || {});
  return html`<div class="page-head"><div><h1>Sharing in ${group}</h1><p>What owners share, the gifts and asks between members, and the bounds your admin set. Owners decide their own accounts in the desktop app.</p></div></div>
  ${panel({ title: "Group rules", sub: "You set the default limit. Your realm admin sets the bounds below.", body: html`
    <div class="row wrap gap-4 mb-4">${field({ id: "def-limit", label: "Default limit for new accounts", hint: html`New accounts in ${group} start with "Don't let others go over ${R.defaultLimit}%". Owners can change theirs.`,
      error: state.ui.limitError, control: html`<select class="select" id="def-limit" data-change="ga-def-limit">${limits.map((v) => html`<option value="${v}" ${v === R.defaultLimit ? "selected" : ""}>${v}%</option>`)}</select>` })}</div>
    <div class="locked">${locked("Highest limit", `${R.highestLimit}%`)}${providers.map(([p, v]) => locked(`Highest for ${KEY_INFO.provider.values.find(([k]) => k === p)?.[1] || p}`, `${v}%`))}${locked("Biggest gift", `${R.biggestGift}%`)}
      ${locked("Leftover margin", `${R.leftoverMargin}%`)}${locked("Ask expiry", `${R.askExpiryDays} days`)}</div>
    <div class="locked-wide mt-3"><div class="muted text-xs">Options you may use for whose quota is used first</div><div class="chips">${R.sortKeys.map((k) => html`<span class="chip">${k === "owner" ? "Try first (people)" : KEY_INFO[k]?.label || k}</span>`)}</div></div>` })}
  <div class="mt-4">${panel({ title: "Accounts", sub: "Read-only. Credentials and provider emails are never shown.", flush: true, body: table({ caption: "Accounts", columns: [
    { label: "Account", render: (a) => html`<div class="row">${avatar(a.owner.name, true)}<div class="cell-main"><span>${a.label}</span><small>${a.provider_name} · ${a.owner.name}</small></div></div>` },
    { label: "Status", render: statusCell },
    { label: "Others stop at", align: "right", render: (a) => (a.limit_pct == null ? html`<span class="muted">on / off</span>` : html`<span class="num">${a.limit_pct}%</span>`) },
    { label: "Limit windows", render: windowsCell },
  ], rows: sharing.accounts, empty: emptyState({ title: "No accounts", body: `Nobody in ${group} has connected an account yet.` }) }) })}</div>
  <div class="grid grid-2 mt-4">
    ${panel({ title: "Gifts", flush: true, body: sharing.gifts.length ? table({ caption: "Gifts", columns: [
      { label: "Gift", render: (x) => html`<div class="cell-main"><span>${x.giver} → ${x.receiver}</span><small>${x.account_label} · ${amount(x)} every week</small></div>` },
      { label: "Status", align: "right", render: (x) => (x.status === "active" ? quiet("Active") : badge("Paused", "warn")) }], rows: sharing.gifts }) : emptyState({ title: "No gifts", body: "Members give in the desktop app." }) })}
    ${panel({ title: "Asks", flush: true, body: sharing.asks.length ? table({ caption: "Asks", columns: [
      { label: "Ask", render: (k) => html`<div class="cell-main"><span>${k.asker} → ${k.owner}</span><small>${k.account_label} · ${amount(k)} for ${{ "1d": "a day", "1w": "a week", until_stopped: "until stopped" }[k.duration] || k.duration}</small></div>` },
      { label: "Status", align: "right", render: () => badge("Waiting", "info") }], rows: sharing.asks }) : emptyState({ title: "No open asks", body: "Members ask in the desktop app." }) })}
  </div>`;
});

// ------------------------------------------------------------------ audit

export const loadAudit = async (signal) => ({ settings: await api.group(signal), audit: await api.groupAudit(signal) });
export const auditView = page(() => {
  const group = groupName();
  const what = (e) => (e.link ? `${e.action} · ${e.link.made_by}'s link of ${fmtDate(e.link.created_at)}` : e.action);
  return html`<div class="page-head"><div><h1>Audit</h1><p>Changes in ${group}: members, invites, rules, gifts and account pauses. Read-only.</p></div></div>
  ${panel({ flush: true, body: table({ caption: "Audit events", columns: [
    { label: "When", render: (e) => html`<span class="nowrap text-sm">${fmtDate(e.at)}</span>` },
    { label: "Who", render: (e) => html`<div class="cell-main"><span>${e.actor || "KeyConnect"}</span><small>${e.source}</small></div>` },
    { label: "What", render: (e) => html`<div class="cell-main"><span>${what(e)}</span>${e.subject ? html`<small>${e.subject}</small>` : ""}</div>` },
    { label: "Change", render: (e) => html`<span class="diff">${e.before ? html`<span class="b">${e.before}</span>` : ""}<span class="a">${e.after}</span></span>` },
  ], rows: g().audit, empty: emptyState({ icon: "history", title: "Nothing yet", body: `Changes in ${group} show up here.` }) }) })}`;
});

// ------------------------------------------------------------------ actions

const msg = (e, fallback = "That did not work. Try again.") => (e?.status && e.status < 500 && e.message && !/^HTTP/.test(e.message) ? e.message : fallback);
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export const actions = {
  ...accountActions,
  "ga-add": () => { state.ui.add = { step: "email", email: "" }; openOverlay(addDialog); },
  "ga-lookup": async () => {
    const a = state.ui.add;
    a.email = document.getElementById("add-email").value.trim().toLowerCase();
    if (!EMAIL.test(a.email)) { a.error = "Enter an email like name@company.com"; refreshOverlay(addDialog); return; }
    a.busy = true; a.error = null; refreshOverlay(addDialog);
    try {
      const r = await api.groupLookup(a.email);
      Object.assign(a, { step: r.kind === "existing" ? "invite" : "new", person: r.person });
    } catch (e) { a.error = msg(e); }
    a.busy = false; refreshOverlay(addDialog);
  },
  "ga-send-invite": async () => {
    const a = state.ui.add; a.busy = true; refreshOverlay(addDialog);
    try { await api.groupInvite(a.email); } catch (e) { a.error = msg(e); a.busy = false; refreshOverlay(addDialog); return; }
    closeOverlay(); await reloadMembers();
  },
  "ga-send-email": async () => {
    const a = state.ui.add; a.busy = true; refreshOverlay(addDialog);
    try {
      const r = await api.groupAddPerson(a.email);
      Object.assign(a, { step: "sent", url: r.join_url, busy: false });
    } catch (e) {
      a.busy = false;
      if (e.status === 409 && /ask-only member/.test(e.message)) { a.error = e.message; } else a.error = msg(e);
      refreshOverlay(addDialog); return;
    }
    refreshOverlay(addDialog);
    try { state.page.data = { ...g(), ...(await loadMembers()) }; } catch { /* the dialog stays */ }
    render();
  },
  "ga-withdraw": async (el) => {
    try { await api.groupWithdraw(el.dataset.id); } catch (e) { toast("Could not withdraw the invitation", msg(e), "alert-triangle"); return; }
    await reloadMembers();
  },
  "ga-remove": (el) => {
    const m = g().members.members.find((x) => x.user_id === el.dataset.id), group = groupName();
    openOverlay(() => modal({ title: `Remove ${m.name} from ${group}?`, body: html`<p>${m.name} stays in ${m.home_group}. Gifts and asks between ${first(m.name)} and ${group} members end now.</p>`,
      foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: `Remove from ${group}`, variant: "danger", action: "ga-remove-confirm", attrs: `data-id="${m.user_id}"` })}` }));
  },
  "ga-remove-confirm": async (el) => {
    try { await api.groupRemove(el.dataset.id); } catch (e) { closeOverlay(); toast("Could not remove", msg(e), "alert-triangle"); return; }
    closeOverlay(); await reloadMembers();
  },
  "ga-link-new": () => { const ls = g().links.lifetimes; state.ui.link = { days: ls.includes("7d") ? "7d" : ls.at(-1), uses: 10 }; openOverlay(linkDialog); },
  "ga-link-days": (el) => { state.ui.link.days = el.value; },
  "ga-link-uses": (el) => { state.ui.link.uses = el.value ? Number(el.value) : null; },
  "ga-link-create": async () => {
    const l = state.ui.link;
    l.days = document.getElementById("ln-days")?.value || l.days;
    l.busy = true; refreshOverlay(linkDialog);
    try { const r = await api.createLink(l.days, l.uses); l.url = r.url; } catch (e) { l.error = msg(e); }
    l.busy = false; refreshOverlay(linkDialog);
    if (l.url) { try { state.page.data = { ...g(), ...(await loadMembers()) }; } catch { /* keep */ } render(); }
  },
  "ga-link-revoke": async (el) => {
    try { await api.revokeLink(el.dataset.id); } catch (e) { toast("Could not revoke the link", msg(e), "alert-triangle"); return; }
    await reloadMembers();
  },
  // spare order
  ...orderActions({ get: () => state.ui.order.order, set: setOrder, ui: () => state.ui.order.ui, prefix: "go" }),
  goPvUser: (el) => { state.ui.order.pv.user = el.value; runPreview(); },
  goPvModel: (el) => { state.ui.order.pv.model = el.value; runPreview(); },
  "ga-order-reset": () => { const o = state.ui.order; o.ui.custom = false; setOrder(structuredClone(g().settings.default_order)); },
  "ga-order-discard": () => { const o = state.ui.order; o.ui.custom = false; setOrder(structuredClone(o.saved)); },
  "ga-order-save": async () => {
    const o = state.ui.order;
    try {
      const s = await api.groupSettings({ token: g().settings.token, spareOrder: o.order });
      g().settings = s; o.saved = structuredClone(s.rules.spareOrder); o.error = null;
    } catch (e) {
      o.error = e.status === 409 ? "Someone else changed the order. Reload to see it, then make your change again." : msg(e, "The order was not saved. Try again.");
    }
    render();
  },
  // sharing
  "ga-def-limit": async (el) => {
    const v = Number(el.value);
    try {
      g().settings = await api.groupSettings({ token: g().settings.token, defaultLimit: v }); state.ui.limitError = null;
    } catch (e) {
      state.ui.limitError = e.status === 409 ? "Someone else changed the rules. Reload, then pick the limit again." : msg(e, "Not saved. Try again.");
    }
    render();
  },
};

export { orderSentence, parts };
