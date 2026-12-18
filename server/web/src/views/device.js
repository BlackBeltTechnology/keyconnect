// "Approve a sign-in" (`/device`): a tool without a browser of its own (pi's `/login keyconnect`) shows a code; the
// person types it here, checks the tool, device, start time and address, then approves (the tool gets a named API key)
// or denies. A link never fills in the code (phishing: pi-provider-package "Device approval resists phishing"), and
// the code is sent only in a CSRF-protected POST body, never in the address.
import { html } from "../lib/html.js";
import { button, panel, pageHead, alert, field, input } from "../components/ui.js";
import { api } from "../api/client.js";
import { state, render } from "../app.js";

const WARNING = "Only approve if you started this sign-in yourself, in a tool on your own computer.";
const when = (iso) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export const load = async () => { state.ui.device = {}; return null; };

export const view = () => {
  const d = state.ui.device || {};
  const head = pageHead({ title: "Approve a sign-in", desc: "A tool on your computer asks to use your KeyConnect account. It gets its own API key, which you can revoke on the API access page." });
  if (d.done) {
    const body = d.done === "approved"
      ? alert({ tone: "ok", title: "Approved", body: `Approved. Go back to ${d.request.client}: it finishes signing in on its own.` })
      : alert({ tone: "info", title: "Denied", body: `Denied. ${d.request.name} was not signed in.` });
    return html`${head}<div class="stack-lg">${body}</div>`;
  }
  const warning = alert({ tone: "warn", title: "Check before you approve", body: WARNING });
  if (d.request) {
    const r = d.request;
    return html`${head}<div class="stack-lg">${warning}
      ${panel({ title: r.name, icon: "terminal-2", body: html`<dl class="kv">
        <dt>Tool</dt><dd>${r.client}</dd><dt>Device</dt><dd>${r.device}</dd>
        <dt>Started</dt><dd data-started="">${when(r.started_at)}</dd><dt>From address</dt><dd><code>${r.ip}</code></dd></dl>`,
        foot: html`${button({ label: "Deny", action: "device-deny", disabled: d.pending })}${button({ label: d.pending ? "Approving…" : "Approve", variant: "primary", action: "device-approve", disabled: d.pending })}` })}</div>`;
  }
  return html`${head}<div class="stack-lg">${warning}
    ${panel({ title: "Code from your tool", icon: "key", body: html`<form id="device-form" data-form="device-lookup" class="stack">
      ${field({ id: "device-code", label: "Code", hint: "Type the code your tool shows, for example WDJB-MJHT.", error: d.error,
        control: input({ id: "device-code", invalid: !!d.error, mono: true, attrs: 'autocomplete="off" autocapitalize="characters" spellcheck="false" maxlength="16"' }) })}
      <div class="row">${button({ label: d.pending ? "Checking…" : "Continue", variant: "primary", type: "submit", disabled: d.pending })}</div></form>` })}</div>`;
};

const failed = (e) => (e.status === 429 ? "Too many wrong codes. Wait a minute and try again."
  : e.status === 404 ? e.message || "This code is not valid."
  : e.code === "keyconnect_group_required" ? "You need an invite to join KeyConnect. Ask a group admin for an invite link."
  : "Could not check the code. Try again.");

const answer = async (kind) => {
  const d = state.ui.device;
  if (!d?.request || d.pending) return;
  d.pending = true; render();
  try {
    await (kind === "approved" ? api.deviceApprove(d.code) : api.deviceDeny(d.code));
    state.ui.device = { done: kind, request: d.request };
  } catch (e) {
    state.ui.device = { error: failed(e) }; // back to the code field: the sign-in is gone or was answered
  }
  render();
};

export const actions = {
  "device-lookup": async (form) => {
    const d = state.ui.device || (state.ui.device = {});
    if (d.pending) return;
    const code = form.querySelector("#device-code").value.trim();
    if (!code) { state.ui.device = { error: "Enter the code shown in your tool." }; render(); return; }
    state.ui.device = { pending: true }; render();
    try {
      state.ui.device = { code, request: await api.deviceLookup(code) };
    } catch (e) {
      state.ui.device = { error: failed(e) };
    }
    render();
  },
  "device-approve": () => answer("approved"),
  "device-deny": () => answer("denied"),
};
