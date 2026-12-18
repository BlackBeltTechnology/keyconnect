// Web client "My group" section for group admins (Ana, platform), plus the invited user's view (Tomás, home data).
import { html } from "./lib/html.js";
import { icon, button, badge, quiet, panel, table, field, input, modal, avatar, alert, kv, segmented, emptyState } from "./components/ui.js";
import { mount, render, openOverlay, refreshOverlay, closeOverlay, toast, themeButton, cycleTheme } from "./kit.js";
import { ACCOUNTS, ASKS, AUDIT, INVITES, MODELS, PEOPLE, PROVIDERS, RULES, REALM_DEFAULT_ORDER, person } from "./data.js";
import { KEY_INFO } from "./rank.js";
import { accountCell, windowsCell, accountStatus, meterHead } from "./views.js";
import { orderEditor, orderActions, orderSentence, orderPreview } from "./order-editor.js";
import { INVITE_DAYS, INVITE_LINKS, INVITE_USES, REALM_INVITE_MAX_DAYS } from "./plugin-data.js";

const GROUP = "platform";
const S = {
  viewer: "ana", page: "members",
  order: structuredClone(RULES[GROUP].spareOrder || REALM_DEFAULT_ORDER),
  orderUi: {},
  add: null, // add-person dialog state
  inviteAnswered: null,
  link: null, // invite link dialog: { days, uses, created }
};
const linkStatus = (l) => (l.status === "live" ? badge("Live", "ok", "link") : l.status === "revoked" ? badge("Revoked", "", "circle-x") : badge("Expired", "", "clock"));
const linkDialog = () => {
  const l = S.link;
  if (l.created) return modal({ title: "Invite link created", body: html`
    <p class="text-sm">Anyone with this link can join ${GROUP} until it expires${l.uses ? ` or ${l.uses} people have used it` : ""}. People who already have an account join as ask-only members if they belong to another group; new people enter their name and email and get a sign-in email.</p>
    <div class="copyable copy-wrap mt-3"><code tabindex="0" class="secret">https://keyconnect.northwind.dev/join/q8Zt3VnR0mKa7xYc2LwP5eJh9sGd1BfU4oNiTyE6Hk</code>${button({ label: "Copy", size: "sm", action: "fakeCopy" })}</div>
    <p class="muted text-sm mt-2">This is the only time the link is shown. If it leaks, revoke it and make a new one.</p>`,
    foot: button({ label: "Done", variant: "primary", action: "close-overlay" }) });
  const days = INVITE_DAYS;
  return modal({ title: `New invite link for ${GROUP}`, body: html`<div class="stack">
    ${field({ id: "ln-days", label: "Expires after", hint: `Your admin allows at most ${REALM_INVITE_MAX_DAYS} days.`, control: html`<select class="select" id="ln-days" data-change="linkDays">${days.map(([v, t]) => html`<option value="${v}" ${v === l.days ? "selected" : ""}>${t}</option>`)}</select>` })}
    ${field({ id: "ln-uses", label: "How many people can use it", control: html`<select class="select" id="ln-uses" data-change="linkUses">${INVITE_USES.map(([v, t]) => html`<option value="${v}" ${v === String(l.uses ?? "") ? "selected" : ""}>${t}</option>`)}</select>` })}
    <p class="muted text-sm">People who join through a link become members, never group admins.</p></div>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "Create link", variant: "primary", action: "linkCreate" })}` });
};
const rules = () => RULES[GROUP];
const savedOrder = () => rules().spareOrder || REALM_DEFAULT_ORDER;
const dirty = () => JSON.stringify(S.order) !== JSON.stringify(savedOrder());

// ---------------------------------------------------------------- shell (same structure as server/web app.js)
const NAV_USER = [["Overview", "layout-dashboard"], ["Cost and tokens", "coins"], ["Performance", "bolt"], ["Reliability", "shield-check"], ["Accounts", "gauge"], ["People", "users"]];
const NAV_GROUP = [["members", "Members", "users-group"], ["accounts", "Group accounts", "plug"], ["order", "Spare order", "arrows-exchange"], ["sharing", "Sharing", "share"], ["audit", "Audit", "history"]];
function shell(title, body) {
  const me = S.viewer === "ana" ? person("u-ana") : person("u-tomas");
  const isGA = S.viewer === "ana";
  const inert = (label, ic) => html`<a class="nav-link" href="#" data-action="inert">${icon(ic)}<span>${label}</span></a>`;
  return html`<a class="skip-link" href="#main">Skip to content</a>
  <div class="shell" data-nav="${S.nav || "closed"}">
    <nav class="sidebar" aria-label="Main">
      <a class="brand" href="#"><span class="brand-mark">${icon("key", "icon-sm")}</span>KeyConnect</a>
      ${inert("API access", "key")}${inert("Desktop app", "device-desktop")}
      <div class="nav-section">Metrics</div>${NAV_USER.map(([l, i]) => (l === "Overview" && !isGA ? html`<a class="nav-link" href="#" aria-current="page">${icon(i)}<span>${l}</span></a>` : inert(l, i)))}
      ${isGA ? html`<div class="nav-section">My group · ${GROUP}</div>${NAV_GROUP.map(([id, l, i]) => html`<a class="nav-link" href="#" data-action="page" data-value="${id}" ${S.page === id ? html`aria-current="page"` : ""}>${icon(i)}<span>${l}</span></a>`)}` : ""}
      <div class="sidebar-foot stack gap-2"><div class="row p-2">${avatar(me.name)}<div class="grow text-sm"><div>${me.name}</div>
        <div class="faint text-xs">${isGA ? "Group admin" : "Member"}</div></div>${button({ icon: "logout", variant: "ghost", size: "sm", title: "Sign out", action: "inert" })}</div></div>
    </nav>
    <div class="main">
      <header class="topbar"><button type="button" class="btn btn-ghost btn-icon menu-btn" data-action="toggleNav" aria-label="Open navigation">${icon("menu-2")}</button><div class="crumbs">${isGA ? html`<span>My group</span>${icon("chevron-right", "icon-sm")}` : ""}<strong>${title}</strong></div>
        ${themeButton()}<div class="demo-bar mock-top" tabindex="0" role="group" aria-label="Mock views"><span class="faint text-xs">Mock: view as</span>${segmented([{ id: "ana", label: "Ana · group admin" }, { id: "tomas", label: "Tomás · invited" }], S.viewer, "viewer", "View as")}</div></header>
      <main id="main" class="content" tabindex="-1">${body}</main>
    </div>
  </div>`;
}

const view = () => {
  if (S.viewer === "tomas") return shell("Overview", invitedPage());
  const [, title] = NAV_GROUP.find(([id]) => id === S.page);
  return shell(title, { members: membersPage, accounts: groupAccountsPage, order: orderPage, sharing: sharingPage, audit: auditPage }[S.page]());
};

// ---------------------------------------------------------------- invited user's view
function invitedPage() {
  const inv = INVITES.find((i) => i.id === "inv-1");
  const card = inv.status === "pending" ? html`<section class="invite" aria-label="Invitation">${avatar("Ana Kovacs")}
      <div class="grow"><strong>Ana invites you to join platform as an ask-only member</strong>
        <p>You can ask platform members for tokens and they can ask you. Your keys, accounts and gifts stay in data. Expires ${inv.expires}.</p></div>
      <div class="invite-actions">${button({ label: "No thanks", variant: "ghost", action: "declineInvite" })}${button({ label: "Join platform", variant: "primary", action: "acceptInvite" })}</div></section>`
    : inv.status === "accepted" ? alert({ tone: "ok", title: "You joined platform as an ask-only member", body: "Your home group is still data. Open the desktop app to ask platform members for tokens." })
    : alert({ tone: "info", title: "Invitation declined", body: "Ana sees it as declined and can invite you again after 24 hours." });
  return html`${card}<div class="page-head"><div><h1>Overview</h1><p>Your usage in data.</p></div></div>
    <div class="grid grid-4">${[["Requests today", "214"], ["Cost at list price", "$3.12"], ["Success", "99.5%"], ["Tokens left (best account)", "64%"]].map(([l, v]) => panel({ body: html`<div class="pt-4"><div class="stat"><span class="stat-label">${l}</span><span class="stat-value">${v}</span></div></div>` }))}</div>
    <p class="faint text-sm mt-6">Rest of the metrics page unchanged (see the live web client).</p>`;
}

// ---------------------------------------------------------------- members
const lastSeen = (m) => (m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`);
function membersPage() {
  const members = PEOPLE.filter((p) => p.home === GROUP || p.askOnly.includes(GROUP));
  const role = (p) => (p.roles.includes("admin") ? badge("Realm admin", "accent") : p.roles.includes("group-admin") && p.home === GROUP ? badge("Group admin", "outline") : "");
  const invites = INVITES.filter((i) => i.group === GROUP && i.status !== "accepted");
  const links = INVITE_LINKS.filter((l) => l.group === GROUP);
  return html`<div class="page-head"><div><h1>Members of ${GROUP}</h1><p>Home members use ${GROUP}'s accounts and spare tokens. Ask-only members belong to another group and can only ask and give. Only a realm admin can remove a home member.</p></div>
    <div class="row">${button({ label: "Add person", icon: "plus", variant: "primary", action: "addPerson" })}</div></div>
  ${panel({ flush: true, body: table({ caption: "Members", columns: [
    { label: "Name", render: (p) => html`<div class="row">${avatar(p.name, true)}<div class="cell-main"><span>${p.name}</span><small>${p.home === GROUP ? p.email : `Can ask for tokens · member of ${p.home}`}</small></div></div>` },
    { label: "Role", render: role },
    { label: "Last active", render: (p) => html`<span class="text-sm muted">${p.lastActive == null ? "Not signed in yet" : lastSeen(p.lastActive)}</span>` },
    { label: "Action", align: "right", render: (p) => (p.home === GROUP
      ? (p.id === "u-ana" ? html`<span class="faint text-xs">You</span>` : "")
      : button({ label: "Remove", size: "sm", variant: "ghost-danger", action: "removeMember", attrs: `data-id="${p.id}"` })) },
  ], rows: members }) })}
  <div class="mt-4"></div>${panel({ title: "Invitations", sub: "Existing users join only after they accept. Invites expire after 7 days.", flush: true, body: invites.length ? table({ caption: "Invitations", columns: [
    { label: "Person", render: (i) => html`<div class="cell-main"><span>${person(i.who).name}</span><small>home: ${person(i.who).home}</small></div>` },
    { label: "Status", render: (i) => (html`<div class="cell-main">${{ pending: badge("Invited", "accent", "hourglass"), declined: badge("Declined", "", "circle-x"), expired: badge("Expired", "", "clock"), withdrawn: badge("Withdrawn", "", "circle-x") }[i.status]}${i.status === "declined" ? html`<small>Can invite again after 24 h</small>` : ""}</div>`) },
    { label: "Sent", render: (i) => html`<div class="cell-main"><span class="cell-plain">${i.sent}</span>${i.status === "pending" ? html`<small>expires ${i.expires}</small>` : ""}</div>` },
    { label: "Action", align: "right", render: (i) => (i.status === "pending" ? button({ label: "Withdraw", size: "sm", variant: "ghost-danger", action: "withdraw", attrs: `data-id="${i.id}"` }) : "") },
  ], rows: invites }) : emptyState({ icon: "users", title: "No open invitations", body: "Invite someone from another group to let them ask for tokens here." }) })}
  <div class="mt-4"></div>${panel({ title: "Invite links", sub: "Share one link in your team chat. Anyone with it can join until it expires or is used up.", flush: true,
    actions: button({ label: "New invite link", size: "sm", icon: "link", action: "linkNew" }),
    body: links.length ? table({ caption: "Invite links", columns: [
    { label: "Made by", render: (l) => html`<div class="cell-main"><span>${person(l.by).name}</span><small>${l.created}</small></div>` },
    { label: "Status", render: linkStatus },
    { label: "Expires", render: (l) => html`<span class="text-sm">${l.expires}</span>` },
    { label: "Used", align: "right", render: (l) => html`<span class="tnum">${l.uses}${l.max ? ` of ${l.max}` : ""}</span>` },
    { label: "Action", align: "right", render: (l) => (l.status === "live" ? button({ label: "Revoke", size: "sm", variant: "ghost-danger", action: "linkRevoke", attrs: `data-id="${l.id}"` }) : "") },
  ], rows: links }) : emptyState({ icon: "link", title: "No invite links", body: "Create one to let people join without adding them one by one." }) })}`;
}

const addDialog = () => {
  const a = S.add;
  const foot = (primary) => html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${primary}`;
  if (a.step === "email") return modal({ title: "Add person", body: html`<p class="muted text-sm">Enter their work email. People already in another group join as ask-only members; everyone else gets an invite to join ${GROUP}.</p>
    ${field({ id: "add-email", label: "Email", error: a.error, control: input({ id: "add-email", type: "email", value: a.email, invalid: !!a.error, attrs: 'autocomplete="off"' }) })}
    <p class="faint text-xs">Mock: try sofia.brandt@northwind.dev (existing, home design), tomas.silva@northwind.dev (already invited), ben.okafor@northwind.dev (already here) or any new address.</p>`,
    foot: foot(button({ label: "Continue", variant: "primary", action: "addLookup" })) });
  if (a.step === "invite") return modal({ title: `Invite ${a.person.name}?`, body: html`
    ${kv([["Email", a.person.email], ["Home group", a.person.home], ["Joins platform as", "Ask-only member"]])}
    ${alert({ tone: "info", body: html`${a.person.name.split(" ")[0]} keeps ${a.person.home} as home group: keys, accounts and gifts stay there. In ${GROUP} they can only ask and give. They join after they accept.` })}`,
    foot: foot(button({ label: "Send invitation", variant: "primary", action: "sendInvite" })) });
  if (a.step === "new") return modal({ title: `Invite ${a.email} to ${GROUP}?`, body: html`
    <p class="text-sm">They get an email with a join link. They sign up with this email (or sign in, if they already have an account), and join ${GROUP} as their home group. The link works only for <b>${a.email}</b> and lasts 7 days.</p>`,
    foot: foot(button({ label: "Send invite", variant: "primary", action: "createUser" })) });
  if (a.step === "created") return modal({ title: `Invite sent to ${a.email}`, body: html`
    <p>They join ${GROUP} when they sign up with this email and open the link. You see them as "Invited" until then.</p>
    ${alert({ tone: "info", body: "If the email doesn't arrive, copy the link below and send it yourself. It is shown once." })}
    <div class="copyable copy-wrap mt-2"><code tabindex="0" class="secret">https://keyconnect.northwind.dev/join/e/Rk2vXq8LmT0pZc4NwHy7sAb3</code>${button({ label: "Copy", size: "sm", action: "fakeCopy" })}</div>`,
    foot: button({ label: "Done", variant: "primary", action: "close-overlay" }) });
  return "";
};

// ---------------------------------------------------------------- group accounts (design D24, task 9.10)
// Accounts owned by the group, not a person: only the group's spare tokens use them (limit 100% by default). Every
// group admin keeps them signed in; members see them on Sharing but cannot change them. Each change saves on its own.
const GA_ACCOUNTS = [
  { id: "ga-1", name: "Team Claude", provider: "anthropic", plan: "Claude Max 20x", kind: "login", status: "needs_login", limit: 100, by: "u-ana", windows: [["5h", 0], ["7d", 41]] },
  { id: "ga-2", name: "Team OpenAI key", provider: "openai", plan: "API key", kind: "key", status: "active", limit: 100, by: "u-ana", windows: [] },
  { id: "ga-3", name: "DeepSeek for builds", provider: "deepseek", plan: "API key", kind: "key", status: "paused", limit: 60, by: "u-ben", windows: [] },
];
const SUBSCRIPTION = { anthropic: "Claude Max", chatgpt: "ChatGPT Plus or Pro", copilot: "GitHub Copilot", gemini: "Gemini" };
const DEVICE_CODE = new Set(["copilot", "chatgpt"]); // providers with a device code; the others: paste the address
const gaStatus = (a) => (a.status === "needs_login" ? badge("Needs sign-in", "warn", "alert-triangle") : a.status === "paused" ? badge("Paused", "", "player-pause") : quiet("Active"));
function groupAccountsPage() {
  const rows = [...GA_ACCOUNTS].sort((a, b) => (b.status === "needs_login") - (a.status === "needs_login"));
  return html`<div class="page-head"><div><h1>Group accounts</h1><p>Accounts that belong to ${GROUP}, not to one person. Only ${GROUP}'s spare tokens use them, so anyone in ${GROUP} can use them up to the limit. Every group admin of ${GROUP} keeps them signed in.</p></div>
    <div class="row">${button({ label: "Connect account", icon: "plus", variant: "primary", action: "gaConnect" })}</div></div>
  ${panel({ flush: true, body: table({ caption: "Group accounts", columns: [
    { label: "Account", render: (a) => html`<div class="cell-main"><span>${a.name}</span><small>${PROVIDERS[a.provider].name} · ${a.plan}</small></div>` },
    { label: "Status", render: gaStatus },
    { label: "Others stop at", align: "right", render: (a) => html`<label class="sr-only" for="ga-limit-${a.id}">Limit for ${a.name}</label><select class="select select-sm" id="ga-limit-${a.id}" data-change="gaLimit" data-id="${a.id}">${[10, 20, 30, 40, 50, 60, 70, 80, 90, 100].map((v) => html`<option value="${v}" ${v === a.limit ? "selected" : ""}>${v}%</option>`)}</select>` },
    { label: "Managed by", render: (a) => html`<span class="text-sm">${person(a.by).name}</span>` },
    { label: "Action", align: "right", render: (a) => html`<div class="row gap-1 wrap ga-actions">
      ${a.status === "needs_login" ? button({ label: "Sign in again", size: "sm", variant: "primary", action: "gaRelogin", attrs: `data-id="${a.id}"` }) : html`<span class="btn btn-sm ga-slot" aria-hidden="true">Sign in again</span>`}
      ${button({ label: "Rename", size: "sm", variant: "ghost", action: "gaRename", attrs: `data-id="${a.id}"` })}
      ${button({ label: a.status === "paused" ? "Resume" : "Pause", size: "sm", variant: "ghost", action: "gaPause", attrs: `data-id="${a.id}"` })}
      ${button({ label: "Disconnect", size: "sm", variant: "ghost-danger", action: "gaDisconnect", attrs: `data-id="${a.id}"` })}</div>` },
  ], rows }) })}
  <p class="faint text-sm mt-4">A group account needing a new sign-in tells every group admin of ${GROUP}. The first one to sign in again fixes it for everyone; the group's other accounts keep working meanwhile.</p>`;
}
const gaDialog = () => {
  const c = S.ga;
  const foot = (primary) => html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${primary}`;
  if (c.step === "pick") return modal({ title: `Connect an account for ${GROUP}`, body: html`<div class="stack">
    ${field({ id: "ga-provider", label: "Provider", control: html`<select class="select" id="ga-provider" data-change="gaProvider">${[["openai", "OpenAI API key"], ["deepseek", "DeepSeek API key"], ["anthropic", "Claude Max (subscription login)"], ["chatgpt", "ChatGPT Plus or Pro (subscription login)"], ["copilot", "GitHub Copilot (subscription login)"]].map(([v, l]) => html`<option value="${v}" ${v === c.provider ? "selected" : ""}>${l}</option>`)}</select>` })}
    ${field({ id: "ga-name", label: "Name", hint: "What members see, for example Team OpenAI key.", control: input({ id: "ga-name", value: c.name || "" }) })}
    ${SUBSCRIPTION[c.provider] ? "" : field({ id: "ga-key", label: "API key", error: c.error, control: input({ id: "ga-key", type: "password", attrs: 'autocomplete="off"' }) })}</div>`,
    foot: foot(button({ label: SUBSCRIPTION[c.provider] ? "Continue" : "Connect", variant: "primary", action: "gaNext" })) });
  if (c.step === "terms") return modal({ title: `Use ${SUBSCRIPTION[c.provider]} for all of ${GROUP}?`, body: html`
    ${alert({ tone: "warn", body: `A personal plan used by a whole group may break ${PROVIDERS[c.provider].name}'s terms and get the plan blocked.` })}
    <p class="text-sm mt-2">Only continue if your company's agreement with ${PROVIDERS[c.provider].name} allows it.</p>`,
    foot: foot(button({ label: "Continue", variant: "primary", action: "gaTermsOk" })) });
  if (c.step === "device") return modal({ title: `Sign in to ${PROVIDERS[c.provider].name}`, body: html`
    <p class="text-sm">Open the sign-in page in a new tab and enter this code. This page updates when you are done.</p>
    <div class="copyable copy-wrap mt-2"><code tabindex="0" class="secret">KQ7M-4TZP</code>${button({ label: "Copy", size: "sm", action: "fakeCopy" })}</div>
    <p class="mt-2">${button({ label: "Open the sign-in page", icon: "external-link", action: "gaLoginDone" })}</p>`,
    foot: button({ label: "Cancel", variant: "ghost", action: "close-overlay" }) });
  if (c.step === "paste") return modal({ title: `Sign in to ${PROVIDERS[c.provider].name}`, body: html`
    <ol class="stack text-sm"><li>${button({ label: "Open the sign-in page", icon: "external-link", size: "sm", action: "inert" })} It opens in a new tab.</li>
      <li>After you sign in, the browser shows an address that does not load. Copy it from the address bar.</li></ol>
    ${field({ id: "ga-url", label: "Paste the address you end up on", error: c.error, control: input({ id: "ga-url", attrs: 'autocomplete="off" placeholder="http://localhost/callback?code=…"' }) })}`,
    foot: foot(button({ label: "Connect", variant: "primary", action: "gaPasteOk" })) });
  if (c.step === "done") return modal({ title: c.relogin ? `${c.name} is signed in again` : `${c.name} is connected`, body: html`<p>${GROUP}'s spare tokens can use it now, up to ${c.relogin ? "its limit" : "100%"}.</p>`,
    foot: button({ label: "Done", variant: "primary", action: "close-overlay" }) });
  return "";
};

// ---------------------------------------------------------------- spare order
function orderPage() {
  const isDefault = JSON.stringify(S.order) === JSON.stringify(REALM_DEFAULT_ORDER);
  return html`<div class="page-head"><div><h1>Spare order</h1><p>When someone in ${GROUP} has used their own accounts and gifts, KeyConnect lends them a member's account that still has room. This sets which one it tries first. It never lets anyone past an owner's limit.</p></div></div>
  <div class="cols-2-1">
    <div class="stack">
      ${panel({ title: "Order", sub: dirty() ? html`<span class="dirty">${icon("alert-circle", "icon-sm")}Not saved yet. The preview already uses it.</span>` : isDefault ? "The default order. Used for the next new conversation." : "Saved. Used for the next new conversation.",
        body: orderEditor({ get: () => S.order, set: (o) => { S.order = o; render(); }, ui: S.orderUi, allowed: rules().sortKeys,
          people: PEOPLE.filter((p) => p.home === GROUP).map((p) => [p.id, p.name]), prefix: "go" }),
        foot: html`<div class="row-between w-full">${button({ label: "Reset to default", variant: "ghost", action: "resetOrder", disabled: isDefault, title: "Expiring tokens first, nobody tried first" })}
          <div class="row">${button({ label: "Discard", variant: "ghost", action: "discardOrder", disabled: !dirty() })}${button({ label: "Save order", variant: "primary", action: "saveOrder", disabled: !dirty() })}</div></div>` })}
    </div>
    <div class="stack">
      ${panel({ title: "Preview", sub: "With the order on the left, right now. Nothing is sent.", body: orderPreview({ order: S.order, group: GROUP, prev: { user: S.orderUi.pv?.user || "u-bob", model: S.orderUi.pv?.model || MODELS[0].id }, prefix: "go" }) })}
    </div>
  </div>`;
}

// ---------------------------------------------------------------- sharing (read-only + default limit)
function sharingPage() {
  const R = rules();
  const lockedCell = (label, v) => html`<div class="cell"><div class="muted text-xs">${label}</div><div class="v">${v}</div></div>`;
  const accts = ACCOUNTS.filter((a) => a.group === GROUP);
  const gifts = accts.flatMap((a) => a.gifts.map((g) => ({ ...g, a })));
  return html`<div class="page-head"><div><h1>Sharing in ${GROUP}</h1><p>What owners share, the gifts and asks between members, and the bounds your admin set. Owners decide their own accounts in the desktop app.</p></div></div>
  ${panel({ title: "Group rules", sub: "You set the default limit. Your realm admin sets the bounds below.", body: html`
    <div class="row wrap gap-4 mb-4">${field({ id: "def-limit", label: "Default limit for new accounts", hint: html`New accounts in ${GROUP} start with "Don't let others go over ${R.defaultLimit}%". Owners can change theirs.`, control: html`<select class="select" id="def-limit" data-change="defLimit">${Array.from({ length: (R.highestLimit - 10) / 5 + 1 }, (_, i) => 10 + i * 5).map((v) => html`<option value="${v}" ${v === R.defaultLimit ? "selected" : ""}>${v}%</option>`)}</select>` })}</div>
    <div class="locked">${lockedCell("Highest limit", `${R.highestLimit}%`)}${lockedCell("Highest for Claude", R.providerHighestLimit.anthropic ? `${R.providerHighestLimit.anthropic}%` : "same")}${lockedCell("Biggest gift", `${R.biggestGift}%`)}
      ${lockedCell("Leftover margin", `${R.leftoverMargin}%`)}${lockedCell("Ask expiry", `${R.askExpiryDays} days`)}</div>
    <div class="locked-wide mt-3"><div class="muted text-xs">Options you may use for whose quota is used first</div><div class="chips">${R.sortKeys.map((k) => html`<span class="chip">${k === "owner" ? "Try first (people)" : KEY_INFO[k].label}</span>`)}</div></div>` })}
  <div class="mt-4">${panel({ title: "Accounts", sub: "Read-only. Credentials and provider emails are never shown.", flush: true, body: table({ caption: "Accounts", columns: [
    { label: "Account", render: (a) => accountCell(a) }, { label: "Status", render: accountStatus },
    { label: "Others stop at", align: "right", render: (a) => (a.limit == null ? html`<span class="muted">on / off</span>` : html`<span class="num">${a.plan === "metered" ? `$${(a.budget * a.limit) / 100}/wk` : `${a.limit}%`}</span>`) },
    { label: meterHead("Limit windows"), labelText: "Limit windows", render: windowsCell },
  ], rows: accts }) })}</div>
  <div class="grid grid-2 mt-4">
    ${panel({ title: "Gifts", flush: true, body: gifts.length ? table({ caption: "Gifts", columns: [
      { label: "Gift", render: (g) => html`<div class="cell-main"><span>${person(g.a.owner).name} → ${person(g.to).name}</span><small>${g.a.name} · ${g.pct}% every ${g.every}</small></div>` },
      { label: "Used", align: "right", render: (g) => html`<span class="num">${g.used}% of ${g.pct}%</span>` }], rows: gifts }) : emptyState({ title: "No gifts", body: "Members give in the desktop app." }) })}
    ${panel({ title: "Asks", flush: true, body: table({ caption: "Asks", columns: [
      { label: "Ask", render: (k) => html`<div class="cell-main"><span>${person(k.from).name} → ${person(k.to).name}</span><small>${ACCOUNTS.find((a) => a.id === k.account).name} · ${k.pct}% for ${k.duration}</small></div>` },
      { label: "Status", align: "right", render: (k) => badge(k.status, k.status === "Waiting" ? "info" : "") }], rows: ASKS }) })}
  </div>`;
}

// ---------------------------------------------------------------- audit (own group only)
const auditPage = () => html`<div class="page-head"><div><h1>Audit</h1><p>Changes in ${GROUP}: members, invites, rules, gifts and account pauses. Read-only.</p></div></div>
  ${panel({ flush: true, body: table({ caption: "Audit events", columns: [
    { label: "When", render: (e) => html`<span class="nowrap text-sm">${e.t}</span>` }, { label: "Who", key: "actor" },
    { label: "What", render: (e) => html`<div class="cell-main"><span>${e.action}</span><small>${e.subject}</small></div>` },
    { label: "Change", render: (e) => html`<span class="diff">${e.before ? html`<span class="b">${e.before}</span>` : ""}<span class="a">${e.after}</span></span>` },
  ], rows: AUDIT.filter((e) => e.group === GROUP) }) })}`;

// ---------------------------------------------------------------- actions
const log = (action, subject, before, after) => AUDIT.unshift({ t: "Just now", actor: "Ana Kovacs", source: "web (group admin)", group: GROUP, action, subject, before, after });
const actions = {
  "cycle-theme": cycleTheme,
  inert: () => toast("Not part of this mock.", "info"),
  toggleNav: () => { S.nav = S.nav === "open" ? "closed" : "open"; render(); },
  viewer: (el) => { S.viewer = el.dataset.value; render(); },
  page: (el) => { S.page = el.dataset.value; S.nav = "closed"; render(); },
  addPerson: () => { S.add = { step: "email", email: "" }; openOverlay(addDialog); },
  addLookup: () => {
    const email = document.getElementById("add-email").value.trim().toLowerCase();
    S.add.email = email;
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) { S.add.error = "Enter an email like name@company.com"; return refreshOverlay(addDialog); }
    const p = PEOPLE.find((x) => x.email === email && x.home); // people without a group get the email invite like new people
    if (p && (p.home === GROUP || p.askOnly.includes(GROUP))) { S.add.error = `Already in ${GROUP}`; return refreshOverlay(addDialog); }
    const open = p && INVITES.find((i) => i.who === p.id && i.group === GROUP && i.status === "pending");
    if (open) { S.add.error = `${p.name} is already invited. The invitation expires ${open.expires}.`; return refreshOverlay(addDialog); }
    S.add.error = null; S.add.person = p; S.add.step = p ? "invite" : "new"; refreshOverlay(addDialog);
  },
  sendInvite: () => { const p = S.add.person; INVITES.unshift({ id: `inv-${Date.now()}`, group: GROUP, who: p.id, by: "u-ana", status: "pending", sent: "Just now", expires: "in 7 days" }); log("Invite sent", p.name, "", "ask-only, pending"); closeOverlay(); toast(`Invitation sent. ${p.name.split(" ")[0]} sees it in the web client.`); },
  createUser: () => { log("Email invite sent", S.add.email, "", `join ${GROUP}`); S.add.step = "created"; refreshOverlay(addDialog); render(); },
  fakeCopy: () => toast("Copied. It won't be shown again."),
  linkNew: () => { S.link = { days: "7", uses: 10, created: false }; openOverlay(linkDialog); },
  linkDays: (el) => { S.link.days = el.value; },
  linkUses: (el) => { S.link.uses = el.value ? Number(el.value) : null; },
  linkCreate: () => { const l = S.link; INVITE_LINKS.unshift({ id: `il-n${INVITE_LINKS.length}`, group: GROUP, by: "u-ana", created: "Just now", expires: l.days === "1h" ? "in 1 hour" : `in ${l.days} ${l.days === "1" ? "day" : "days"}`, uses: 0, max: l.uses, status: "live" });
    AUDIT.unshift({ t: "Just now", actor: "Ana Kovacs", source: "web (group admin)", group: GROUP, action: "Invite link created", subject: `Link for ${GROUP}`, before: "", after: `expires ${INVITE_LINKS[0].expires}, ${l.uses ? `up to ${l.uses} ${l.uses === 1 ? "person" : "people"}` : "no limit on people"}` });
    l.created = true; refreshOverlay(linkDialog); render(); },
  linkRevoke: (el) => { const l = INVITE_LINKS.find((x) => x.id === el.dataset.id); l.status = "revoked"; l.expires = "revoked just now";
    AUDIT.unshift({ t: "Just now", actor: "Ana Kovacs", source: "web (group admin)", group: GROUP, action: "Invite link revoked", subject: `Link for ${GROUP}`, before: "live", after: "revoked" }); render(); },
  withdraw: (el) => { const i = INVITES.find((x) => x.id === el.dataset.id); i.status = "withdrawn"; log("Invite withdrawn", person(i.who).name, "pending", "withdrawn"); render(); },
  removeMember: (el) => { const p = person(el.dataset.id); openOverlay(() => modal({ title: `Remove ${p.name} from ${GROUP}?`, body: html`<p>${p.name} stays in ${p.home}. Gifts and asks between ${p.name.split(" ")[0]} and ${GROUP} members end now.</p>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "Remove from platform", variant: "danger", action: "confirmRemove", attrs: `data-id="${p.id}"` })}` })); },
  confirmRemove: (el) => { const p = person(el.dataset.id); p.askOnly = p.askOnly.filter((g) => g !== GROUP); log("Ask-only member removed", p.name, "ask-only", "removed"); closeOverlay(); },
  resetOrder: () => { S.order = structuredClone(REALM_DEFAULT_ORDER); S.orderUi.custom = false; render(); },
  discardOrder: () => { S.order = structuredClone(savedOrder()); S.orderUi.custom = false; render(); },
  saveOrder: () => { log("Spare order changed", GROUP, orderSentence(savedOrder()), orderSentence(S.order)); rules().spareOrder = structuredClone(S.order); render(); },
  defLimit: (el) => { const b = rules().defaultLimit; rules().defaultLimit = Number(el.value); log("Default limit changed", GROUP, `${b}%`, `${el.value}%`); render(); },
  gaConnect: () => { S.ga = { step: "pick", provider: "openai" }; openOverlay(gaDialog); },
  gaProvider: (el) => { S.ga.provider = el.value; S.ga.name = document.getElementById("ga-name").value; refreshOverlay(gaDialog); },
  gaNext: () => {
    const c = S.ga; c.name = document.getElementById("ga-name").value.trim() || (SUBSCRIPTION[c.provider] ? `Team ${PROVIDERS[c.provider].name}` : `Team ${PROVIDERS[c.provider].name} key`);
    if (SUBSCRIPTION[c.provider]) { c.step = "terms"; return refreshOverlay(gaDialog); }
    if (!document.getElementById("ga-key").value.trim()) { c.error = "Paste the API key"; return refreshOverlay(gaDialog); }
    GA_ACCOUNTS.push({ id: `ga-${GA_ACCOUNTS.length + 1}`, name: c.name, provider: c.provider, plan: "API key", kind: "key", status: "active", limit: 100, by: "u-ana", windows: [] });
    log("Group account connected", c.name, "", "limit 100%"); c.step = "done"; refreshOverlay(gaDialog); render();
  },
  gaTermsOk: () => { S.ga.step = DEVICE_CODE.has(S.ga.provider) ? "device" : "paste"; refreshOverlay(gaDialog); },
  gaLoginDone: () => { const c = S.ga; if (c.relogin) { const a = GA_ACCOUNTS.find((x) => x.id === c.relogin); a.status = "active"; log("Group account signed in again", a.name, "needs sign-in", "active"); }
    else { GA_ACCOUNTS.push({ id: `ga-${GA_ACCOUNTS.length + 1}`, name: c.name, provider: c.provider, plan: SUBSCRIPTION[c.provider], kind: "login", status: "active", limit: 100, by: "u-ana", windows: [] }); log("Group account connected", c.name, "", "limit 100%"); }
    c.step = "done"; refreshOverlay(gaDialog); render(); },
  gaPasteOk: () => { if (!document.getElementById("ga-url").value.trim()) { S.ga.error = "Paste the whole address from the address bar"; return refreshOverlay(gaDialog); } actions.gaLoginDone(); },
  gaRelogin: (el) => { const a = GA_ACCOUNTS.find((x) => x.id === el.dataset.id); S.ga = { step: DEVICE_CODE.has(a.provider) ? "device" : "paste", provider: a.provider, name: a.name, relogin: a.id }; openOverlay(gaDialog); },
  gaLimit: (el) => { const a = GA_ACCOUNTS.find((x) => x.id === el.dataset.id); log("Group account limit changed", a.name, `${a.limit}%`, `${el.value}%`); a.limit = Number(el.value); render(); },
  gaPause: (el) => { const a = GA_ACCOUNTS.find((x) => x.id === el.dataset.id); const was = a.status; a.status = a.status === "paused" ? "active" : "paused"; log(a.status === "paused" ? "Group account paused" : "Group account resumed", a.name, was, a.status); render(); },
  gaRename: (el) => { const a = GA_ACCOUNTS.find((x) => x.id === el.dataset.id); S.ga = { step: "rename", id: a.id };
    openOverlay(() => modal({ title: `Rename ${a.name}`, body: field({ id: "ga-rename", label: "Name", control: input({ id: "ga-rename", value: a.name }) }),
      foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "Save name", variant: "primary", action: "gaRenameOk", attrs: `data-id="${a.id}"` })}` })); },
  gaRenameOk: (el) => { const a = GA_ACCOUNTS.find((x) => x.id === el.dataset.id); const v = document.getElementById("ga-rename").value.trim(); if (v && v !== a.name) { log("Group account renamed", v, a.name, v); a.name = v; } closeOverlay(); },
  gaDisconnect: (el) => { const a = GA_ACCOUNTS.find((x) => x.id === el.dataset.id);
    openOverlay(() => modal({ title: `Disconnect ${a.name}?`, body: html`<p>${GROUP}'s spare tokens stop using it now. Conversations on it move to another account.</p>`,
      foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "Disconnect", variant: "danger", action: "gaDisconnectOk", attrs: `data-id="${a.id}"` })}` })); },
  gaDisconnectOk: (el) => { const i = GA_ACCOUNTS.findIndex((x) => x.id === el.dataset.id); log("Group account disconnected", GA_ACCOUNTS[i].name, "connected", "disconnected"); GA_ACCOUNTS.splice(i, 1); closeOverlay(); },
  acceptInvite: () => { const i = INVITES.find((x) => x.id === "inv-1"); i.status = "accepted"; person("u-tomas").askOnly.push(GROUP); render(); },
  declineInvite: () => { INVITES.find((x) => x.id === "inv-1").status = "declined"; render(); },
};
for (const [k, f] of Object.entries(orderActions({ get: () => S.order, set: (o) => { S.order = o; render(); }, ui: S.orderUi, prefix: "go" }))) actions[k] = f;
mount(view, actions);
