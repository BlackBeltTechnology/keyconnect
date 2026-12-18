// KeyConnect plugin UI (realm admins), rendered inside the LiteLLM admin site's plugin iframe (admin-plugin, design D7,
// D8, D16, D20, D21). Ported from the approved mock (mockups/admin-surfaces/js/plugin.js): same pages, markup and
// actions; data from /kc-plugin/api through store.js. LiteLLM posts {type: "litellm-auth", session_claim} to this frame;
// it is accepted only from the parent window on our own origin and exchanged for a plugin session.
import { html } from "../lib/html.js";
import { duration } from "../lib/format.js";
import { icon, button, badge, quiet, panel, table, field, input, modal, drawer, kv, avatar, alert, emptyState, select, setSprite } from "../components/ui.js";
import { mount, render, openOverlay, closeOverlay, toast } from "./kit.js";
import { api, onSessionLost } from "./api.js";
import * as store from "./store.js";
import { S, act, reload, message } from "./ctx.js";
import { ACCOUNTS, AUDIT, GROUPS, PEOPLE, PROVIDERS, RULES, TOKENS, INVITE_LINKS, INVITE, REALM_DEFAULT_ORDER, GIFTS, ME, person, gid } from "./store.js";
import { KEY_INFO, ALL_KEYS, binding, windowsCell, accountStatus, orderSentence } from "./views.js";
import { keysPage, pageActions } from "./pages.js";
import { peoplePage, requestsPage, healthPage, adminActions, providerHead } from "./admin.js";
import { modelsPage, modelActions } from "./models.js";

setSprite("/kc-plugin/vendor/icons.svg");
const NAV = [
  ["Setup", [["groups", "Groups", "users-group"], ["models", "Models", "list-details"], ["pool", "Accounts and providers", "server"]]],
  ["People and access", [["people", "People", "users"], ["keys", "Keys", "key"]]],
  ["Operations", [["requests", "Requests", "route"], ["health", "Health", "activity"], ["audit", "Audit log", "history"]]],
];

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


const ident = () => {
  const a = S.auth;
  if (a.state === "ok") return html`<div class="pl-ident" title="Signed in through LiteLLM">${icon("shield-check", "icon-sm ok")}<span><b>${a.user}</b><small>Signed in through LiteLLM as ${a.user}</small></span></div>`;
  if (a.state === "bad") return html`<div class="pl-ident">${icon("alert-triangle", "icon-sm warn")}<span>Not signed in<small>${a.reason}</small></span></div>`;
  if (a.state === "waiting") return html`<div class="pl-ident">${icon("hourglass", "icon-sm")}<span>Signing in<small>waiting for LiteLLM</small></span></div>`;
  return html`<div class="pl-ident">${icon("info-circle", "icon-sm")}<span>Standalone preview<small>no LiteLLM sign-in</small></span></div>`;
};

// ---------------------------------------------------------------- shell
const navItem = ([id, label, ic]) => html`<button class="nav-link" data-action="tab" data-value="${id}" aria-current="${S.tab === id ? "page" : "false"}">${icon(ic, "icon-sm")}${label}</button>`;
const PAGES = () => ({ groups: groupsPage, models: modelsPage, people: peoplePage, keys: keysPage, pool: poolPage, requests: requestsPage, health: healthPage, audit: auditPage });
const body = () => {
  if (S.auth.state === "bad") return emptyState({ icon: "lock", title: "Open KeyConnect from the LiteLLM admin site", body: S.auth.reason });
  if (!S.ready) return html`<p class="muted" role="status">Loading…</p>`;
  return html`${S.loadError ? alert({ tone: "warn", body: `Some data could not be loaded: ${S.loadError}` }) : ""}${PAGES()[S.tab]()}`;
};
const view = () => html`<div class="pl-shell">
  <nav class="pl-nav" aria-label="KeyConnect">
    ${NAV.map(([title, items]) => html`<div class="nav-section">${title}</div>${items.map(navItem)}`)}
    <a class="nav-link" href="${ME.web}/metrics?scope=all" target="_blank" rel="noopener" data-usage>${icon("chart-bar", "icon-sm")}Usage<span class="sr-only"> (opens the web client in a new tab)</span>${icon("external-link", "icon-sm nav-ext")}</a>
    <div class="sidebar-foot">${ident()}</div>
  </nav>
  <main class="pl-body" id="main">${body()}</main>
</div>`;

// ---------------------------------------------------------------- Accounts and providers
function tightestCell(a) {
  if (a.plan === "rate_limited" || a.plan === "unlimited") return html`<span class="muted text-xs">No time window</span>`;
  if (a.plan === "metered") return html`<div class="cell-main"><span class="tnum">${a.price ? html`$${a.price.in.toFixed(2)} in · $${a.price.out.toFixed(2)} out <span class="muted">per 1M tokens</span>` : html`<span class="muted">Pay per token</span>`}</span><small>$${a.spent7d.toFixed(2)}${a.budget ? ` of $${a.budget}` : ""} spent this week</small></div>`;
  if (!a.windows.length) return html`<span class="muted text-xs">Usage not read yet</span>`;
  const w = a.windows.reduce((m, x) => (x.used > m.used ? x : m), a.windows[0]);
  const tone = a.limit != null && w.used >= a.limit ? "danger" : "";
  return html`<div class="win" title="${w.name} window: ${w.used}% used${w.resetIn != null ? `, resets in ${duration(w.resetIn)}` : ""}."><span>${w.name}</span>
    <span class="track"><span class="fill ${tone}" data-w="${w.used}"></span>${a.limit != null ? html`<span class="lim" data-left="${a.limit}"></span>` : ""}</span>
    <span class="tnum nowrap">${w.used}% used${tone ? html` <b class="text-danger">over the share</b>` : ""}${w.resetIn != null ? html`<span class="faint"> · resets ${duration(w.resetIn)}</span>` : ""}</span></div>`;
}
/** Whose account: a person, a group account (D24: no owner, its group, who manages it) or a shared provider (D18). */
const whose = (a) => (a.shared ? "Shared with all groups" : a.groupAccount ? `Group account · ${a.group}${a.managedBy ? ` · managed by ${a.managedBy}` : ""}` : `${person(a.owner).name} · ${a.group}`);
function poolPage() {
  const f = S.pool;
  const inGroup = (a) => f.group === "all" || a.group === f.group || a.shared;
  const gifts = GIFTS.filter((g) => f.group === "all" || g.group.name === f.group);
  const rows = ACCOUNTS.filter((a) => inGroup(a) && (f.provider === "all" || a.provider === f.provider) && (f.status === "all" || a.status === f.status));
  const provs = Object.keys(PROVIDERS).filter((p) => rows.some((a) => a.provider === p));
  const opt = (id, label, cur, opts) => field({ id, label, control: html`<select class="select" id="${id}" data-change="poolFilter" data-key="${id.slice(2)}">${opts.map(([v, l]) => html`<option value="${v}" ${v === cur ? "selected" : ""}>${l}</option>`)}</select>` });
  const cols = [
    { label: "Account", render: (a) => html`<button class="link-cell" data-row-main data-action="poolDetail" data-id="${a.id}" title="Details of ${a.name}"><span>${a.name}</span><small>${whose(a)}${a.shared ? (a.keyEnd ? ` · key ends ${a.keyEnd}` : "") : !a.groupAccount && a.tier ? ` · ${a.tier}` : ""}</small></button>` },
    { label: "Status", render: accountStatus },
    { label: "Quota, or price per token", render: tightestCell },
    { label: "Others may use", align: "right", render: (a) => (a.shared ? html`<span class="muted text-sm">each group up to its cap</span>` : a.limit == null ? html`<span class="muted">all, when shared</span>` : html`<span class="tnum">${a.plan === "metered" && a.budget ? `$${(a.budget * a.limit) / 100}` : `${a.limit}%`}</span>`) },
  ];
  return html`<div class="page-head"><div><h1>Accounts and providers</h1><p>Every connected account, grouped by provider, with how full it is or what it costs. Pause one account or a whole provider for everyone. Keys, passwords and provider emails are never shown.</p></div>
    ${button({ label: "Add shared provider", icon: "plus", variant: "primary", action: "sharedAdd" })}</div>
  <div class="toolbar-row">
    ${opt("f-group", "Group", f.group, [["all", "All groups"], ...GROUPS.map((g) => [g.name, g.name])])}
    ${opt("f-provider", "Provider", f.provider, [["all", "All providers"], ...Object.entries(PROVIDERS).map(([k, v]) => [k, v.name])])}
    ${opt("f-status", "Status", f.status, [["all", "Any status"], ["active", "Active"], ["refresh_failing", "Refresh failing"], ["needs_login", "Needs a new sign-in"], ["admin_disabled", "Paused by an admin"]])}
    <span class="muted text-sm ml-auto">${rows.length} accounts</span>
  </div>
  ${provs.length ? html`<div class="pool-sub"><p class="muted text-sm">Bars show the limit that runs out first; the mark is where others must stop.</p><div class="tool-actions">${button({ label: "Expand all", size: "sm", variant: "ghost", action: "provAll", attrs: 'data-open="1"' })}${button({ label: "Collapse all", size: "sm", variant: "ghost", action: "provAll", attrs: 'data-open="0"' })}</div></div>
  <div class="stack prov-stack">${provs.map((p) => provPanel(p, table({ caption: `${PROVIDERS[p].name} accounts`, rowMain: true, columns: cols, rows: rows.filter((a) => a.provider === p) }), rows.filter((a) => a.provider === p)))}</div>`
    : emptyState({ icon: "filter", title: ACCOUNTS.length ? "No account matches" : "No accounts yet", body: ACCOUNTS.length ? "Clear a filter to see more." : "People connect their accounts in the desktop app." })}
  ${provs.length ? html`<p class="muted text-sm mt-2">Select an account to see every limit window and to pause it.</p>` : ""}
  <div class="mt-6">${panel({ title: "Gifts", sub: "Tokens one person gives another from their account.", flush: true, body: gifts.length ? table({ caption: "Gifts", columns: [
    { label: "From", render: (g) => html`<div class="cell-main"><span>${g.giver.name}</span><small>${g.account.label} · ${g.group.name}</small></div>` },
    { label: "To", render: (g) => g.receiver.name },
    { label: "Amount", render: (g) => html`<span class="tnum">${g.unit === "usd" ? `$${g.amount}` : `${g.amount}%`}</span> <span class="muted text-sm">${g.unit === "usd" ? "per 7 days" : "of every window"}</span>` },
    { label: "Action", align: "right", render: (g) => button({ label: "End gift", size: "sm", variant: "ghost-danger", action: "endGiftAsk", attrs: `data-id="${g.id}"` }) },
  ], rows: gifts }) : emptyState({ icon: "share", title: "No gifts", body: "Nobody is giving tokens right now." }) })}</div>`;
}

const sharedBody = (a) => html`${kv([["Status", accountStatus(a)], ["Key", `${a.keyEnd ? `ends ${a.keyEnd}, ` : ""}stored encrypted`], ["Price", a.price ? `$${a.price.in.toFixed(2)} in, $${a.price.out.toFixed(2)} out per 1M tokens` : "from the price list"], ["Weekly budget", `$${a.budget}, $${a.spent7d.toFixed(2)} spent`], ["Tried", "after own accounts and the group's spare tokens"]])}
  <h3 class="text-sm">Each group's cap this week</h3>
  ${table({ caption: "Group caps", columns: [
    { label: "Group", render: (g) => g },
    { label: "Cap", align: "right", render: (g) => html`<span class="tnum">${a.groupCap[g]}% · $${((a.budget * a.groupCap[g]) / 100).toFixed(0)}</span>` },
    { label: "Spent", align: "right", render: (g) => html`<span class="tnum">$${(a.groupSpent[g] || 0).toFixed(2)}</span>` },
  ], rows: Object.keys(a.groupCap) })}`;
const detailDrawer = (id) => () => {
  const a = ACCOUNTS.find((x) => x.id === id);
  if (!a) return drawer({ title: "Account", body: html`<p class="muted">This account is gone.</p>` });
  const pname = PROVIDERS[a.provider]?.name || a.provider, b = binding(a);
  const pause = a.status === "admin_disabled" ? button({ label: "Resume", variant: "primary", action: "resume", attrs: `data-id="${a.id}"` }) : button({ label: "Pause for everyone", action: "pause", attrs: `data-id="${a.id}"` });
  if (a.groupAccount) return drawer({ title: a.name, sub: `${pname}${a.tier ? ` · ${a.tier}` : ""} · ${whose(a)}`, body: html`
  ${kv([["Status", accountStatus(a)], ["Plan", a.plan.replace("_", " ")], ["Belongs to", `${a.group}, as a group account`], ["Managed by", a.managedBy || "no one now"],
    ["Used by", `${a.group}'s spare tokens only`], ["Others stop at", a.limit == null ? "on / off" : `${a.limit}%`],
    ["Limit that runs out first", b.resetIn == null ? "none" : `${b.name}, resets in ${duration(b.resetIn)}`]])}
  <h3 class="text-sm">Limit windows</h3>${windowsCell(a)}
  <p class="muted text-sm">A group admin of ${a.group} connects, renames and signs in again to group accounts in the web client (My group, Group accounts).</p>`,
    foot: html`${pause}${button({ label: "Disconnect", variant: "ghost-danger", action: "gaDisconnect", attrs: `data-id="${a.id}"` })}` });
  return drawer({ title: a.name, sub: a.shared ? `${pname} · shared with all groups` : `${pname}${a.tier ? ` · ${a.tier}` : ""} · ${person(a.owner).name} · ${a.group}`, body: a.shared ? sharedBody(a) : html`
  ${kv([["Status", accountStatus(a)], ["Plan", a.plan.replace("_", " ")], ["Sharing", a.sharing ? "Group may use it" : "Owner only"], ["Others stop at", a.limit == null ? "on / off" : `${a.limit}%`],
    ["Limit that runs out first", b.resetIn == null ? "none" : `${b.name}, resets in ${duration(b.resetIn)}`]])}
  <h3 class="text-sm">Limit windows</h3>${windowsCell(a)}
  <h3 class="text-sm">Gifts</h3>${a.gifts.length ? a.gifts.map((g) => html`<div class="text-sm">${g.toName} · ${g.pct}${g.unit === "usd" ? " USD" : "%"} · approved ${g.approved}</div>`) : html`<p class="muted text-sm">No gifts.</p>`}
  <h3 class="text-sm">Cooldowns and refusals</h3>${a.status === "refresh_failing" ? alert({ tone: "warn", body: "Token refresh failing. Closed to others; the owner keeps being retried." }) : html`<p class="muted text-sm">None.</p>`}`,
  foot: pause });
};

const provPanel = (p, panelBody, accts) => {
  const h = providerHead(p), open = !S.provClosed.has(p), id = `prov-${p}`;
  const attention = accts.filter((a) => a.status !== "active").length;
  return html`<section class="panel prov-panel" aria-labelledby="${id}-h">
    <header class="panel-head prov-head"><h3 id="${id}-h"><button class="prov-toggle" data-action="provToggle" data-id="${p}" aria-expanded="${String(open)}" aria-controls="${id}-body">${icon("chevron-right", "icon-sm prov-chev")}<span>${h.title}</span></button></h3>
      <div class="panel-sub">${h.sub}${!open && attention ? html` · <b class="text-warn">${attention} need${attention === 1 ? "s" : ""} attention</b>` : ""}</div>
      <div class="row prov-actions">${h.actions}</div></header>
    <div class="panel-body flush" id="${id}-body" ${open ? "" : "hidden"}>${panelBody}</div></section>`;
};

// ---------------------------------------------------------------- Groups
const grpForm = () => { const f = S.grp.form; return modal({ title: f.mode === "new" ? "New group" : `Rename ${S.grp.sel}`, body: html`
  ${field({ id: "grp-name", label: "Group name", error: f.err, control: input({ id: "grp-name", value: f.name, invalid: !!f.err, attrs: 'data-input="grpName" autocomplete="off"' }) })}
  ${f.mode === "new" ? html`<p class="muted text-sm">It starts with the default limits and no members. Then appoint a group admin and share an invite link, or place people on the People page.</p>` : html`<p class="muted text-sm">Members, accounts, keys, gifts and usage history stay with the group.</p>`}`,
  foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: f.mode === "new" ? "Create group" : "Rename", variant: "primary", action: "grpSave" })}` }); };
const clone = (x) => JSON.parse(JSON.stringify(x));
const draft = () => S.grp.draft || (S.grp.draft = clone(RULES[S.grp.sel]));
const forSave = (d) => ({ ...d, spareOrder: d.spareOrder || REALM_DEFAULT_ORDER });

function firstRun() {
  const f = S.first;
  return html`<div class="first-run">${panel({ body: html`<div class="stack">
    <div><h1>Welcome to KeyConnect</h1><p class="muted">One step before anyone can use it: create the first group. You join it, and then add people to it.</p></div>
    ${field({ id: "fr-name", label: "Group name", hint: "For example your team's name. You can rename it later.", error: f.err, control: input({ id: "fr-name", value: f.name, placeholder: "team", invalid: !!f.err, attrs: 'data-input="firstName" autocomplete="off"' }) })}
    <div class="row">${button({ label: "Create group", variant: "primary", action: "firstCreate" })}</div></div>` })}</div>`;
}

const DAY_CHOICES = [1, 7, 14, 30];
function groupsPage() {
  if (!GROUPS.length) return firstRun();
  const name = S.grp.sel, d = draft(), saved = RULES[name];
  const dirty = JSON.stringify(d) !== JSON.stringify(saved);
  const members = PEOPLE.filter((p) => p.home === name);
  const askOnly = PEOPLE.filter((p) => p.askOnly.includes(name));
  const links = INVITE_LINKS.filter((l) => l.group === name);
  const admins = members.filter((p) => p.roles.includes("group-admin"));
  const candidates = members.filter((p) => !p.roles.includes("group-admin"));
  const pct = (from, to) => Array.from({ length: (to - from) / 5 + 1 }, (_, i) => from + i * 5);
  const sel = (key, opts, label, fmt = (v) => `${v}%`) => html`<select class="select" id="r-${key}" aria-label="${label}" data-change="rule" data-key="${key}">${opts.map((v) => html`<option value="${v}" ${v === d[key] ? "selected" : ""}>${fmt(v)}</option>`)}</select>`;
  const row = (label, hint, control) => html`<div class="set-row"><div><div class="set-label">${label}</div>${hint ? html`<div class="muted text-xs">${hint}</div>` : ""}</div><div>${control}</div></div>`;
  const order = d.spareOrder || REALM_DEFAULT_ORDER;
  const orderBad = order.filter((e) => !d.sortKeys.includes(e.key));
  const keyLabel = (k) => (k === "owner" ? "Try first" : KEY_INFO[k].label);
  return html`<div class="grp-page"><div class="page-head"><div><h1>Groups</h1><p>Create groups, set the limits each works within, and choose who runs it. Place people in a group on the People page.</p></div></div>
  <div class="grp-tabs"><div class="grp-tablist" role="tablist" aria-label="Groups">${GROUPS.map((g) => html`<button class="tab" role="tab" aria-selected="${String(g.name === name)}" data-action="pickGroup" data-value="${g.name}">${g.name}</button>`)}</div>
    ${button({ icon: "plus", size: "sm", variant: "ghost", title: "New group", action: "grpNew", attrs: "data-grp-add" })}</div>
  <div class="grp-detail">
  <div class="grp-head"><div class="grp-title"><h2>${name}</h2><span class="muted text-sm">${members.length} ${members.length === 1 ? "member" : "members"}${askOnly.length ? ` · ${askOnly.length} from other groups can ask` : ""} · ${admins.length ? `group admin ${admins.map((p) => p.name).join(", ")}` : "no group admin yet"}</span></div>
    <div class="grp-actions">${button({ label: "Rename", size: "sm", variant: "ghost", action: "grpRename" })}${button({ label: "Delete group", size: "sm", variant: "ghost-danger", action: "grpDelete" })}</div></div>
  <div class="settings">
    <section aria-labelledby="h-bounds"><h2 id="h-bounds" class="set-title">Sharing limits</h2><p class="muted text-sm">Account owners and the group admin choose within these. They protect owners, so only you set them.</p>
      ${row("Highest share", "Owners can't let others use more of an account than this", sel("highestLimit", pct(10, 100), "Highest share"))}
      ${row("Highest share for Claude accounts", "A lower limit for one provider", html`<select class="select" id="r-prov" aria-label="Highest share for Claude accounts" data-change="ruleProv">${[["", "Same as above"], ...pct(10, d.highestLimit).map((v) => [v, `${v}%`])].map(([v, l]) => html`<option value="${v}" ${String(v) === String(d.providerHighestLimit.anthropic ?? "") ? "selected" : ""}>${l}</option>`)}</select>`)}
      ${row("Biggest gift", "The most one person can give another", sel("biggestGift", pct(5, d.highestLimit), "Biggest gift"))}
      ${row("Safety margin for leftovers", "Kept back when an owner gives away what they won't use", sel("leftoverMargin", pct(0, 50), "Safety margin for leftovers"))}
      ${row("Asks expire after", "An unanswered ask for tokens lapses", sel("askExpiryDays", Array.from({ length: 30 }, (_, i) => i + 1), "Asks expire after", (v) => `${v} ${v === 1 ? "day" : "days"}`))}
      ${row("Members can move the group's spare tokens in their queue", "For example to use the group's leftovers before their own accounts. Off: the spare tokens are always tried last", html`<label class="switch" for="r-spareMovable"><input type="checkbox" role="switch" id="r-spareMovable" data-change="ruleMovable" ${d.spareMovable !== false ? "checked" : ""}><span class="sr-only">Members can move the group's spare tokens in their queue</span></label>`)}
    </section>
    <section aria-labelledby="h-order"><h2 id="h-order" class="set-title">Whose quota is used first</h2>
      <p class="muted text-sm">The group admin decides this for the group. Now: <b class="text-strong">${orderSentence(order)}</b>${d.spareOrder ? " (set by the group admin)" : " (the default)"}.</p>
      <div class="set-sub">Options the group admin may use</div>
      <fieldset class="chips mt-2"><legend class="sr-only">Options the group admin may use</legend>${ALL_KEYS.map((k) => html`<label class="chip-toggle" for="sk-${k}"><input type="checkbox" id="sk-${k}" data-change="sortKey" data-key="${k}" ${d.sortKeys.includes(k) ? "checked" : ""}><span>${keyLabel(k)}</span></label>`)}</fieldset>
      ${orderBad.length ? html`<div class="mt-3">${alert({ tone: "danger", title: "Can't save", body: html`The group's current order uses ${orderBad.map((e) => keyLabel(e.key)).join(", ")}. Keep it allowed, or reset the order to the default.` })}</div>` : ""}
      ${d.spareOrder ? html`<div class="mt-3">${button({ label: "Reset the group's order to the default", size: "sm", variant: "ghost", action: "resetGroupOrder" })}</div>` : ""}
    </section>
    <section aria-labelledby="h-admins"><h2 id="h-admins" class="set-title">Group admins</h2><p class="muted text-sm">They manage ${name}'s members, invitations, whose quota is used first and the default share, in the web client.</p>
      ${admins.length ? admins.map((p) => html`<div class="set-row"><div class="row">${avatar(p.name, true)}<span>${p.name}</span></div>${button({ label: "Remove", size: "sm", variant: "ghost-danger", action: "rmAdmin", attrs: `data-id="${p.id}"` })}</div>`) : html`<p class="oe-empty mt-2">No group admin. Only you can change this group's settings.</p>`}
      ${candidates.length ? html`<div class="set-row"><div class="grow">${select({ id: "new-admin", label: "Member to appoint", options: candidates.map((p) => [p.id, p.name]) })}</div>${button({ label: "Appoint", icon: "plus", size: "sm", action: "addAdmin" })}</div>` : ""}
      ${S.grp.adminErr ? html`<p class="field-error" role="alert">${S.grp.adminErr}</p>` : ""}
    </section>
    <section aria-labelledby="h-links"><h2 id="h-links" class="set-title">Invite links</h2><p class="muted text-sm">Made by the group admin in the web client, or by you in Add people. Revoke one that leaked.</p>
      ${row("Longest lifetime of a link", "For every group; links made earlier keep their expiry", html`<select class="select" id="r-linkmax" aria-label="Longest lifetime of a link" data-change="linkMax">${DAY_CHOICES.map((v) => html`<option value="${v}" ${v === INVITE.maxDays ? "selected" : ""}>${v} ${v === 1 ? "day" : "days"}</option>`)}</select>`)}
      ${links.length ? html`<ul class="plain-list members mt-2">${links.map((l) => html`<li><span class="row"><span class="cell-main"><span>Link by ${l.byName || person(l.by).name}</span><small>${l.expires} · used ${l.uses}${l.max ? ` of ${l.max}` : ""}</small></span></span>
        ${l.status === "live" ? button({ label: "Revoke", size: "sm", variant: "ghost-danger", action: "linkRevokeAdmin", attrs: `data-id="${l.id}"` }) : badge(l.status === "revoked" ? "Revoked" : "Expired")}</li>`)}</ul>` : html`<p class="muted text-sm mt-2">No invite links.</p>`}
    </section>
    <section aria-labelledby="h-members"><h2 id="h-members" class="set-title">Members</h2><p class="muted text-sm">${members.length} in ${name}${askOnly.length ? `, ${askOnly.length} from other groups who can ask for tokens` : ""}.</p>
      <ul class="plain-list members mt-2">${members.map((p) => html`<li><span class="row">${avatar(p.name, true)}<span class="cell-main"><span>${p.name}</span><small>${p.email}</small></span></span>${p.roles.includes("group-admin") ? badge("Group admin", "outline") : p.roles.includes("admin") ? badge("Realm admin", "accent") : quiet("Member", false)}</li>`)}
        ${askOnly.map((p) => html`<li><span class="row">${avatar(p.name, true)}<span class="cell-main"><span>${p.name}</span><small>member of ${p.home}, can ask for tokens here</small></span></span>${badge("Can ask", "outline")}</li>`)}</ul>
    </section>
  </div>
  ${dirty ? html`<div class="savebar" role="region" aria-label="Unsaved changes"><span class="dirty">${icon("alert-circle", "icon-sm")}Unsaved changes to ${name}</span>
    ${S.grp.saveErr ? html`<span class="field-error" role="alert">${S.grp.saveErr}</span>` : ""}
    <div class="row">${button({ label: "Discard", variant: "ghost", action: "discard" })}${button({ label: "Save", variant: "primary", action: "saveRules", disabled: orderBad.length > 0 })}</div></div>` : ""}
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
    { label: "When", render: (e) => html`<span class="nowrap text-sm">${e.t}</span>` },
    { label: "Who", render: (e) => html`<div class="cell-main"><span>${e.actor}</span><small>via ${e.source}</small></div>` },
    { label: "What", render: (e) => html`<div class="cell-main"><span>${e.action}${e.outcome === "refused" ? html` ${badge("Refused", "danger", "circle-x")}` : ""}</span><small>${e.subject}${e.group ? ` · ${e.group}` : ""}</small></div>` },
    { label: "Change", render: (e) => html`<span class="change">${e.before ? html`<span class="b">${e.before}</span>` : ""}<span class="a">${e.before ? icon("arrow-right", "icon-sm") : ""}${e.after || (e.before ? "removed" : "")}</span></span>` },
  ], rows: AUDIT, empty: emptyState({ icon: "history", title: "No events match", body: "Widen the filters." }) }) })}`;
}
function auditParams() {
  const f = S.audit, since = AGES[f.when] ? new Date(Date.now() - AGES[f.when] * 86400000).toISOString() : "";
  return { group: f.group === "all" ? "" : gid(f.group), source: f.source === "all" ? "" : f.source, outcome: f.outcome === "all" ? "" : f.outcome, q: f.q, since };
}
let auditTimer = null;
const reloadAudit = () => { clearTimeout(auditTimer); auditTimer = setTimeout(async () => { await store.loadAudit(auditParams()).catch(() => {}); render(); }, 250); };

// ---------------------------------------------------------------- actions
const acct = (el) => ACCOUNTS.find((a) => a.id === el.dataset.id);
const NAME_RX = /^[a-z0-9][a-z0-9 -]{1,30}$/;
mount(view, {
  tab: (el) => { S.tab = el.dataset.value; if (el.dataset.group) { S.grp.sel = el.dataset.group; S.grp.draft = null; }
    history.replaceState(null, "", `${location.search}#${S.tab}`); render(); reload(S.tab).then(render);
    const to = el.dataset.focus && document.getElementById(el.dataset.focus);
    if (to) { to.scrollIntoView({ block: "start" }); to.setAttribute("tabindex", "-1"); to.focus({ preventScroll: true }); } else document.getElementById("main")?.scrollTo(0, 0); },
  poolFilter: (el) => { S.pool[el.dataset.key] = el.value; render(); },
  poolDetail: (el) => openOverlay(detailDrawer(el.dataset.id)),
  pause: (el) => { const a = acct(el); openOverlay(() => modal({ title: `Pause ${a.name}?`, body: html`<p>${a.groupAccount ? `KeyConnect stops routing to ${a.group}'s group account ${a.name} at once, for everyone in ${a.group}. Its group admins see "Paused by an admin" and can't resume it.` : `KeyConnect stops routing to ${person(a.owner).name}'s ${a.name} at once, for everyone including ${person(a.owner).name}. The owner sees "Paused by an admin". Active gifts on it are skipped, not ended.`}</p>${S.err ? alert({ tone: "danger", body: S.err }) : ""}`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "Pause account", variant: "danger", action: "confirmPause", attrs: `data-id="${a.id}"` })}` })); },
  confirmPause: async (el) => { const a = acct(el); const r = await act(() => api.pause(a.id), "pool");
    if (r?.error) return toast(r.error, "warn"); closeOverlay(); toast(`${a.name} is paused. ${a.groupAccount ? `${a.group}'s group admins see` : `${person(a.owner).name} sees`} "Paused by an admin".`); },
  gaDisconnect: (el) => { const a = acct(el); openOverlay(() => modal({ title: `Disconnect ${a.name}?`, body: html`<p>${a.group}'s spare tokens stop using it at once, and KeyConnect deletes its sign-in or key. A group admin of ${a.group} can connect it again in the web client.</p>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "Disconnect", variant: "danger", action: "gaDisconnectOk", attrs: `data-id="${a.id}"` })}` })); },
  gaDisconnectOk: async (el) => { const a = acct(el); const r = await act(() => api.disconnect(a.id), "pool"); closeOverlay();
    if (r?.error) return toast(r.error, "warn"); toast(`${a.name} is disconnected. ${a.group}'s spare tokens no longer use it.`); },
  resume: async (el) => { const a = acct(el); const r = await act(() => api.resume(a.id), "pool"); if (r?.error) return toast(r.error, "warn"); closeOverlay(); toast(`${a.name} routes again.`); },
  linkRevokeAdmin: async (el) => { const l = INVITE_LINKS.find((x) => x.id === el.dataset.id); const r = await act(() => api.revokeLink(l.id), "groups");
    if (r?.error) return toast(r.error, "warn"); render(); toast(`${l.byName || person(l.by).name}'s link revoked. It stops working at once.`); },
  linkMax: async (el) => { const r = await act(() => api.setInviteMax(Number(el.value)), "groups"); if (r?.error) toast(r.error, "warn"); render(); },
  firstName: (el) => { S.first.name = el.value; },
  firstCreate: async () => { const n = (document.getElementById("fr-name")?.value || S.first.name).trim().toLowerCase();
    if (!NAME_RX.test(n)) { S.first.err = "Use 2 to 31 letters, digits, spaces or dashes."; S.first.name = n; render(); document.getElementById("fr-name")?.focus(); return; }
    const r = await act(() => api.createGroup(n, true), null);
    if (r?.error) { S.first.err = r.error; render(); return; }
    S.grp.sel = n; S.grp.draft = null; S.first = null; S.tab = "people"; history.replaceState(null, "", `${location.search}#people`); render();
    document.querySelector('[data-action="addOpen"]')?.focus(); },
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
  provToggle: (el) => { const p = el.dataset.id; S.provClosed.has(p) ? S.provClosed.delete(p) : S.provClosed.add(p); render(); document.querySelector(`[data-action="provToggle"][data-id="${p}"]`)?.focus(); },
  provAll: (el) => { S.provClosed = el.dataset.open === "1" ? new Set() : new Set(Object.keys(PROVIDERS)); render(); },
  pickGroup: (el) => { S.grp.sel = el.dataset.value; S.grp.draft = null; S.grp.saveErr = ""; S.grp.adminErr = ""; render(); },
  rule: (el) => {
    const d = draft(); d[el.dataset.key] = Number(el.value);
    for (const k of ["defaultLimit", "biggestGift"]) d[k] = Math.min(d[k], d.highestLimit);
    for (const p of Object.keys(d.providerHighestLimit)) d.providerHighestLimit[p] = Math.min(d.providerHighestLimit[p], d.highestLimit);
    render();
  },
  ruleMovable: (el) => { draft().spareMovable = el.checked; render(); },
  ruleProv: (el) => { const d = draft(); if (el.value) d.providerHighestLimit.anthropic = Number(el.value); else delete d.providerHighestLimit.anthropic; render(); },
  sortKey: (el) => { const d = draft(), k = el.dataset.key; d.sortKeys = el.checked ? [...d.sortKeys, k] : d.sortKeys.filter((x) => x !== k); render(); },
  discard: () => { S.grp.draft = null; S.grp.saveErr = ""; render(); },
  resetGroupOrder: () => { draft().spareOrder = null; render(); },
  saveRules: async () => {
    const name = S.grp.sel, d = draft(), id = gid(name);
    let clamps = [];
    try { clamps = (await api.previewRules(id, forSave(d))).clamps; } catch (e) { S.grp.saveErr = message(e); return render(); }
    S._commit = async () => {
      const resetOnly = !d.spareOrder && RULES[name].spareOrder;
      const r = await act(async () => { if (resetOnly) { const o = await api.resetOrder(id, TOKENS[name]); TOKENS[name] = o.token; } return api.saveRules(id, forSave(d), TOKENS[name]); }, "groups");
      if (r?.error) { S.grp.saveErr = r.error; closeOverlay(); return; }
      S.grp.draft = null; S.grp.saveErr = ""; closeOverlay();
      toast(`Rules for ${name} saved.${clamps.length ? ` ${clamps.length} clamp${clamps.length > 1 ? "s" : ""} applied and the people affected are notified.` : ""}`);
    };
    const spareLast = RULES[name].spareMovable !== false && d.spareMovable === false; // admin-plugin "Spare tokens movable switch"
    if (!clamps.length && !spareLast) return S._commit();
    const spareNote = spareLast ? html`<p>Every member of ${name} gets the group's spare tokens back at the end of their queue. Their other items keep their order.</p>` : "";
    openOverlay(() => modal({ title: clamps.length ? "Save and clamp?" : "Save the sharing limits?", body: html`${spareNote}${clamps.length ? html`<p>Lower bounds change these stored values at once. The people are notified and every clamp is audited.</p>
      <ul class="effects">${clamps.map((c) => html`<li>${c}</li>`)}</ul>` : ""}`,
      foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: clamps.length ? "Save and clamp" : "Save", variant: clamps.length ? "danger" : "primary", action: "commitRules" })}` }));
  },
  commitRules: () => S._commit(),
  addAdmin: async () => { const id = document.getElementById("new-admin")?.value; const p = person(id); if (!id) return;
    const r = await act(() => api.appoint(gid(S.grp.sel), id), "groups"); S.grp.adminErr = r?.error || ""; render();
    if (!r?.error) toast(`${p.name} is now group admin of ${S.grp.sel}. "My group" appears in their web client.`); },
  rmAdmin: async (el) => { const p = person(el.dataset.id); const r = await act(() => api.unappoint(gid(S.grp.sel), p.id), "groups"); S.grp.adminErr = r?.error || ""; render();
    if (!r?.error) toast(`${p.name} is no longer a group admin.`); },
  auditFilter: (el) => { S.audit[el.dataset.key] = el.value; reloadAudit(); },
  auditQ: (el) => { S.audit.q = el.value; reloadAudit(); },
  ...pageActions,
  ...adminActions,
  ...modelActions,
});

// Deep link: #keys opens Keys (docs screenshots). LiteLLM itself loads the frame without a hash.
const fromHash = () => { const t = location.hash.slice(1); if (t && t !== S.tab && PAGES()[t]) { S.tab = t; render(); } };
addEventListener("hashchange", fromHash);
fromHash();
if (S.auth.state === "standalone") boot(null); // outside LiteLLM: only useful with an existing plugin session (tests)
else if (window.__kcClaim) boot(window.__kcClaim);
