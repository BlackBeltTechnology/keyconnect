// Keys page and the shared actions (revoke key, end gift), ported from the approved mock
// (mockups/admin-surfaces/js/plugin-pages.js).
import { html } from "../lib/html.js";
import { badge, quiet, button, panel, table, modal, emptyState, avatar } from "../components/ui.js";
import { openOverlay, closeOverlay, toast } from "./kit.js";
import { api } from "./api.js";
import { act } from "./ctx.js";
import { KEYS } from "./store.js";

const who = (name, sub) => html`<div class="row">${avatar(name, true)}<div class="cell-main"><span>${name}</span>${sub ? html`<small>${sub}</small>` : ""}</div></div>`;

/** On the People page, under the people. */
export function keysPanel() {
  return html`<div class="mt-6"></div>${panel({ title: "API keys", sub: "Revoke a lost or leaked one.", flush: true, body: table({ caption: "Keys", columns: [
    { label: "Key", render: (k) => html`<div class="cell-main"><span>${k.name}</span><small>created ${k.created}</small></div>` },
    { label: "Owner", render: (k) => who(k.ownerName, "") },
    { label: "Group", filter: "choice", value: (k) => k.group || "None", render: (k) => k.group || html`<span class="muted">None</span>` },
    { label: "Last used", filter: "date", value: (k) => k.lastUsedAt, render: (k) => html`<span class="text-sm">${k.lastUsed}</span>` },
    { label: "Status", filter: "choice", value: (k) => (k.status === "active" ? "Active" : "Suspended"), render: (k) => (k.status === "active" ? quiet("Active") : html`${badge("Suspended", "warn", "alert-triangle")}<div class="muted text-xs">the owner has no group right now</div>`) },
    { label: "Action", align: "right", render: (k) => button({ label: "Revoke", size: "sm", variant: "ghost-danger", action: "keyRevoke", attrs: `data-id="${k.id}"` }) },
  ], rows: KEYS, empty: emptyState({ icon: "key", title: "No keys yet", body: "People create keys in the web client." }) }) })}`;
}

export const pageActions = {
  keyRevoke: (el) => { const k = KEYS.find((x) => x.id === el.dataset.id); openOverlay(() => modal({ title: `Revoke "${k.name}"?`, body: html`<p>${k.ownerName}'s key stops working at once and can't be restored. They can create a new one in the KeyConnect web client.</p>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: "Revoke key", variant: "danger", action: "keyRevokeOk", attrs: `data-id="${k.id}"` })}` })); },
  keyRevokeOk: async (el) => { const k = KEYS.find((x) => x.id === el.dataset.id); const r = await act(() => api.revokeKey(k.id), "people"); closeOverlay();
    if (r?.error) return toast(r.error, "warn"); toast(`Key "${k.name}" revoked on every server; ${k.ownerName} is notified and the revoke is audited.`); },
};
