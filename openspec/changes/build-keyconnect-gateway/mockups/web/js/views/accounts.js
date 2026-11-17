// Accounts: list, account detail (quota, sharing editor per plan type, guests, token health), connect wizard.
import { html } from "../lib/html.js";
import { chart, gauge } from "../lib/charts.js";
import * as f from "../lib/format.js";
import { icon, button, badge, panel, statPanel, quotaBar, quotaKey, usageTone, table, tabs, segmented, field, input, select, toggle, alert, emptyState,
  kv, pageHead, modal, status, planBadge, providerLogo, avatar, steps, copyable, gwLink } from "../components/ui.js";
import { me, groupAccounts as accounts, providers, groupUsers as users, groups, userById, accountById, series, timeAxis, policy } from "../data/mock.js";
import { state, render, openOverlay, closeOverlay, toast } from "../app.js";
import { myCapacity, reserveOf } from "./user.js";

const ownerName = (a) => (a.owner === me.id ? "You" : userById(a.owner).name);
/** One split bar, labelled in place: owner (named), named grants, public, free. Used by list + detail. */
export function splitBar(a, w, { marker, right, compact } = {}) {
  const who = a.owner === me.id ? "You" : userById(a.owner).name.split(" ")[0];
  const items = [{ kind: "owner", label: compact ? who : `${who} (owner)`, pct: w.split.owner }, { kind: "grant", label: "Gifts", pct: w.split.grant }, { kind: "public", label: "Group", pct: w.split.public }];
  return quotaBar({ label: w.label, right: `${f.pct(w.used)} used`, marker, aria: `${a.label} ${w.label}`,
    segments: items.map((i) => ({ pct: i.pct, kind: i.kind, label: `${i.label}: ${Math.round(i.pct)}%` })),
    meta: html`${quotaKey(items, compact ? null : 100 - w.used)}${right || ""}` });
}

const subjectName = (g) => userById(g.subject).name;

function capacityCell(a) {
  if (a.windows) {
    return html`<div class="stack" style="gap:var(--space-3);min-width:320px">${a.windows.map((w) => splitBar(a, w, { compact: true }))}</div>`;
  }
  const b = a.budget; const used = (b.used / b.cap) * 100;
  return html`<div style="min-width:320px">${quotaBar({ label: b.period === "balance" ? "Prepaid balance" : `Budget per ${b.period}`, right: b.unit === "usd" ? `${f.usd(b.used)} of ${f.usd(b.cap)}` : `${f.tokens(b.used)} of ${f.tokens(b.cap)}`,
    segments: [{ pct: used, kind: usageTone(used) }] })}</div>`;
}

const shareSummary = (a) => {
  const s = a.share;
  if (s.mode === "percent") return s.public || s.grants.length ? html`<div class="cell-main"><span>Others up to ${s.limit ?? 60}%</span><small>${s.grants.length ? s.grants.map((g) => `${userById(g.subject).name.split(" ")[0]} gets ${g.pct}%`).join(", ") : "no gifts"}</small></div>` : badge("Only the owner", "outline", "lock");
  return html`<div class="cell-main"><span>${s.mode === "usd" ? f.usd(s.public) : `${f.tokens(s.public)} tokens`} to group / ${s.period}</span><small>${s.grants.length ? `${s.grants.length} gift${s.grants.length > 1 ? "s" : ""}` : "no gifts"}</small></div>`;
};

/* ---------------- detail ---------------- */
export const actions = {
  "acct-detail-tab": (el) => { const id = location.hash.split("/").pop(); state.ui[`acct-${id}`] = el.dataset.value; render(); },
  reauth: () => toast("Browser opened for sign-in", "Finish signing in there. This page updates by itself.", "external-link"),
  "share-limit": (el) => { state.ui.shareDraft.limit = +el.value; render(); document.getElementById("s-limit")?.focus(); },
  "share-open": (el) => { state.ui.shareDraft.open = el.checked; if (!el.checked) state.ui.shareDraft.public = 0; },
  "share-unit": (el) => { state.ui.shareDraft.mode = el.dataset.value; state.ui.shareDraft.public = el.dataset.value === "usd" ? 150 : 70e6; render(); },
  "share-reset": () => { state.ui.shareDraft = null; render(); },
  "share-save": () => { const d = state.ui.shareDraft; const a = accountById(d.id); a.share = { ...a.share, public: d.public, limit: d.limit, open: d.open, grants: d.grants, mode: d.mode }; toast("Saved", "Applies to the next request.", "circle-check"); },
  "grant-remove": (el) => { state.ui.shareDraft.grants.splice(+el.dataset.i, 1); render(); },
  "grant-add": () => openOverlay(() => modal({ title: "Give someone tokens", body: html`
    ${field({ id: "gr-who", label: "Person", hint: `Only people in ${me.group} can get tokens.`, control: select({ id: "gr-who", options: users.filter((u) => u.id !== me.id).map((u) => [`user:${u.id}`, u.name]) }) })}
    ${field({ id: "gr-pct", label: "How much, fresh every window", control: html`<div class="input-group">${input({ id: "gr-pct", value: "10", type: "number" })}<span class="muted">%</span></div>` })}`,
    foot: html`${button({ label: "Cancel", action: "close-overlay" })}${button({ label: "Give", variant: "primary", action: "grant-added" })}` })),
  "grant-added": () => { const [type, subject] = document.getElementById("gr-who").value.split(":"); state.ui.shareDraft.grants.push({ type, subject, pct: +document.getElementById("gr-pct").value || 10 }); closeOverlay(); },
  disconnect: () => openOverlay(() => modal({ title: "Disconnect this account?", body: html`<p>The stored credential is deleted and guests lose access immediately. Usage history is kept for reports.</p>`,
    foot: html`${button({ label: "Keep account", action: "close-overlay" })}${button({ label: "Disconnect", variant: "danger", action: "close-overlay" })}` })),
  saved: () => toast("Saved"),
};
