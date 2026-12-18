// Keys page and the shared actions (revoke key, end gift), ported from the approved mock
// (mockups/admin-surfaces/js/plugin-pages.js).
import { html } from "../lib/html.js";
import { badge, quiet, button, panel, table, field, input, modal, emptyState, avatar } from "../components/ui.js";
import { openOverlay, closeOverlay, render, toast } from "./kit.js";
import { api } from "./api.js";
import { act } from "./ctx.js";
import { GROUPS, GIFTS, KEYS } from "./store.js";

export const P = { keys: { q: "", group: "all" } };

const head = (title, desc) => html`<div class="page-head"><div><h1>${title}</h1><p>${desc}</p></div></div>`;
const groupSelect = (id, cur, action) => field({ id, label: "Group", control: html`<select class="select" id="${id}" data-change="${action}">${[["all", "All groups"], ...GROUPS.map((g) => [g.name, g.name])].map(([v, l]) => html`<option value="${v}" ${v === cur ? "selected" : ""}>${l}</option>`)}</select>` });
const who = (name, sub) => html`<div class="row">${avatar(name, true)}<div class="cell-main"><span>${name}</span>${sub ? html`<small>${sub}</small>` : ""}</div></div>`;

export function keysPage() {
  const f = P.keys, q = f.q.toLowerCase();
  const rows = KEYS.filter((k) => (f.group === "all" || k.group === f.group) && (!q || `${k.name} ${k.ownerName} ${k.group}`.toLowerCase().includes(q)));
  return html`${head("Keys", "Every API key in use. Search by person or key name, and revoke a lost or leaked key.")}
  <div class="toolbar-row">
    ${field({ id: "k-q", label: "Search", control: input({ id: "k-q", value: f.q, placeholder: "name, key or group", attrs: 'data-input="keysQ"' }) })}
    ${groupSelect("k-group", f.group, "keysGroup")}
    <span class="muted text-sm ml-auto">${rows.length} keys</span>
  </div>
  ${panel({ flush: true, body: table({ caption: "Keys", columns: [
    { label: "Key", render: (k) => html`<div class="cell-main"><span>${k.name}</span><small>created ${k.created}</small></div>` },
    { label: "Owner", render: (k) => who(k.ownerName, k.group) },
    { label: "Last used", render: (k) => html`<span class="text-sm">${k.lastUsed}</span>` },
    { label: "Status", render: (k) => (k.status === "active" ? quiet("Active") : html`${badge("Suspended", "warn", "alert-triangle")}<div class="muted text-xs">the owner has no group right now</div>`) },
    { label: "Action", align: "right", render: (k) => button({ label: "Revoke", size: "sm", variant: "ghost-danger", action: "keyRevoke", attrs: `data-id="${k.id}"` }) },
  ], rows, empty: emptyState({ icon: "key", title: KEYS.length ? "No key matches" : "No keys yet", body: KEYS.length ? "Clear a filter to see more." : "People create keys in the web client." }) }) })}`;
}

export const pageActions = {
  keysGroup: (el) => { P.keys.group = el.value; render(); },
  keysQ: (el) => { P.keys.q = el.value; render(); },
  keyRevoke: (el) => { const k = KEYS.find((x) => x.id === el.dataset.id); openOverlay(() => modal({ title: `Revoke "${k.name}"?`, body: html`<p>${k.ownerName}'s key stops working at once and can't be restored. They can create a new one in the KeyConnect web client.</p>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "Revoke key", variant: "danger", action: "keyRevokeOk", attrs: `data-id="${k.id}"` })}` })); },
  keyRevokeOk: async (el) => { const k = KEYS.find((x) => x.id === el.dataset.id); const r = await act(() => api.revokeKey(k.id), "keys"); closeOverlay();
    if (r?.error) return toast(r.error, "warn"); toast(`Key "${k.name}" revoked on every server; ${k.ownerName} is notified and the revoke is audited.`); },
  endGiftAsk: (el) => { const g = GIFTS.find((x) => x.id === el.dataset.id); openOverlay(() => modal({ title: `End ${g.giver.name.split(" ")[0]}'s gift to ${g.receiver.name.split(" ")[0]}?`,
    body: html`<p>${g.receiver.name} can no longer use ${g.giver.name}'s ${g.account.label} through this gift. Both are notified. ${g.giver.name.split(" ")[0]} can give a new gift later.</p>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "End gift", variant: "danger", action: "endGift", attrs: `data-id="${g.id}"` })}` })); },
  endGift: async (el) => { const g = GIFTS.find((x) => x.id === el.dataset.id); const r = await act(() => api.endGift(g.id), "pool"); closeOverlay();
    if (r?.error) return toast(r.error, "warn"); toast(`Gift to ${g.receiver.name} ended; both people are notified.`); },
};
