// Keys page and the shared actions (revoke key, end gift). Other realm-admin pages are in plugin-admin.js.
import { html } from "./lib/html.js";
import { badge, quiet, button, panel, table, field, input, modal, emptyState, avatar } from "./components/ui.js";
import { openOverlay, closeOverlay, render, toast } from "./kit.js";
import { ACCOUNTS, GROUPS, person } from "./data.js";
import { KEYS } from "./plugin-data.js";

export const P = { keys: { q: "", group: "all" } };

const head = (_id, title, desc) => html`<div class="page-head"><div><h1>${title}</h1><p>${desc}</p></div></div>`;
const groupSelect = (id, cur, action) => field({ id, label: "Group", control: html`<select class="select" id="${id}" data-change="${action}">${[["all", "All groups"], ...GROUPS.map((g) => [g.name, g.name])].map(([v, l]) => html`<option value="${v}" ${v === cur ? "selected" : ""}>${l}</option>`)}</select>` });
const who = (id, sub) => html`<div class="row">${avatar(person(id).name, true)}<div class="cell-main"><span>${person(id).name}</span>${sub ? html`<small>${sub}</small>` : ""}</div></div>`;

// ---------------------------------------------------------------- Accounts: Keys
export function keysPage() {
  const f = P.keys;
  const rows = KEYS.filter((k) => (f.group === "all" || k.group === f.group) && (!f.q || `${k.name} ${person(k.owner).name}`.toLowerCase().includes(f.q.toLowerCase())));
  return html`${head("keys", "Keys", "Every API key in use. Search by person or key name, and revoke a lost or leaked key.")}
  <div class="toolbar-row">
    ${field({ id: "k-q", label: "Search", control: input({ id: "k-q", value: f.q, placeholder: "name, key or group", attrs: 'data-input="keysQ"' }) })}
    ${groupSelect("k-group", f.group, "keysGroup")}
    <span class="muted text-sm ml-auto">${rows.length} keys</span>
  </div>
  ${panel({ flush: true, body: table({ caption: "Keys", columns: [
    { label: "Key", render: (k) => html`<div class="cell-main"><span>${k.name}</span><small>created ${k.created}</small></div>` },
    { label: "Owner", render: (k) => who(k.owner, k.group) },
    { label: "Last used", render: (k) => html`<span class="text-sm">${k.lastUsed}</span>` },
    { label: "Status", render: (k) => (k.status === "active" ? quiet("Active") : html`${badge("Suspended", "warn", "alert-triangle")}<div class="muted text-xs">owner is in two groups; fix in Keycloak</div>`) },
    { label: "Action", align: "right", render: (k) => button({ label: "Revoke", size: "sm", variant: "ghost-danger", action: "keyRevoke", attrs: `data-id="${k.id}"` }) },
  ], rows, empty: emptyState({ icon: "key", title: "No key matches", body: "Clear a filter to see more." }) }) })}`;
}

export const pageActions = {
  keysGroup: (el) => { P.keys.group = el.value; render(); },
  keysQ: (el) => { P.keys.q = el.value; render(); },
  keyRevoke: (el) => { const k = KEYS.find((x) => x.id === el.dataset.id); openOverlay(() => modal({ title: `Revoke "${k.name}"?`, body: html`<p>${person(k.owner).name}'s key stops working at once and can't be restored. They can create a new one in the KeyConnect web client.</p>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "Revoke key", variant: "danger", action: "keyRevokeOk", attrs: `data-id="${k.id}"` })}` })); },
  keyRevokeOk: (el) => { const i = KEYS.findIndex((x) => x.id === el.dataset.id); const [k] = KEYS.splice(i, 1); closeOverlay(); toast(`Key "${k.name}" revoked on every server; ${person(k.owner).name} is notified and the revoke is audited.`); },
  endGiftAsk: (el) => { const a = ACCOUNTS.find((x) => x.id === el.dataset.id), to = person(el.dataset.to); openOverlay(() => modal({ title: `End ${person(a.owner).name.split(" ")[0]}'s gift to ${to.name.split(" ")[0]}?`,
    body: html`<p>${to.name} can no longer use ${person(a.owner).name}'s ${a.name} through this gift. Both are notified. ${person(a.owner).name.split(" ")[0]} can give a new gift later.</p>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "End gift", variant: "danger", action: "endGift", attrs: `data-id="${a.id}" data-to="${to.id}"` })}` })); },
  endGift: (el) => { const a = ACCOUNTS.find((x) => x.id === el.dataset.id); a.gifts = a.gifts.filter((g) => g.to !== el.dataset.to); closeOverlay(); toast(`Gift to ${person(el.dataset.to).name} ended; both people are notified.`); },
};
