// "API access": the one place tools connect. Endpoint, personal API keys, copy-only setup snippets per tool.
// KeyConnect never writes tool config files; tools that read /v1/models stay current (pi's models.json is a fixed list the user fills in, unless the KeyConnect pi package is used). Ported from mockups/web/js/views/api.js.
import { html } from "../lib/html.js";
import { icon, button, panel, pageHead, table, copyable, copyButton, badge, quiet, alert, segmented, skeletonPanels, errorState, modal, field, input, updatedNote } from "../components/ui.js";
import { api } from "../api/client.js";
import { state, render, load as reload, toast, openOverlay, closeOverlay, ago } from "../app.js";

/** Copy-only snippets. `server` is https://<domain> (no /v1, no trailing slash); model ids are provider-prefixed. */
export function toolSnippets(server) {
  const base = `${server}/v1`;
  return {
    pi: { name: "pi", where: "Your shell: install the KeyConnect pi package", code: "pi install npm:@blackbelt-technology/pi-keyconnect",
      login: `Then sign in with /login keyconnect → "KeyConnect": enter the server address ${base}, then pick "Sign in with the browser" (approve it on the page pi shows; pi gets its own key) or "Paste an API key" from this page.`,
      env: { where: "Or set KEYCONNECT_BASE_URL and KEYCONNECT_API_KEY instead.", code: `export KEYCONNECT_BASE_URL=${base}
export KEYCONNECT_API_KEY=<your key>` },
      manual: { where: "~/.pi/agent/models.json. Fill in `models` with the ids you want from GET /v1/models; the two below are examples", code: `{
  "providers": {
    "keyconnect-manual": {
      "baseUrl": "${base}",
      "apiKey": "$KEYCONNECT_API_KEY",
      "api": "openai-responses",
      "models": [{ "id": "anthropic/claude-sonnet-4-5" }, { "id": "openai/gpt-5.1" }]
    }
  }
}` } },
    claude: { name: "Claude Code", where: "Shell profile or the tool's settings", code: `export ANTHROPIC_BASE_URL=${server}
export ANTHROPIC_AUTH_TOKEN=$KEYCONNECT_API_KEY` },
    codex: { name: "Codex", where: "~/.codex/config.toml", code: `# Codex reads the key from $KEYCONNECT_API_KEY
[model_providers.keyconnect]
name = "KeyConnect"
base_url = "${base}"
env_key = "KEYCONNECT_API_KEY"
wire_api = "responses"` },
    sdk: { name: "OpenAI SDK", where: "Your code (Responses API)", code: `# reads the key from $KEYCONNECT_API_KEY
client = OpenAI(base_url="${base}", api_key=os.environ["KEYCONNECT_API_KEY"])
client.responses.create(model="anthropic/claude-sonnet-4-5", input="Hello")` },
  };
}

const snippetBlock = (where, code) => html`<div class="stack gap-2"><div class="row-between"><span class="faint text-sm">${icon("file-text", "icon-sm")} ${where}</span>
        ${copyButton({ text: code, label: "Copy" })}</div>
        <pre class="code" tabindex="0">${code}</pre></div>`;

export const serverOf = (access) => access.base_url.replace(/\/v1\/?$/, "");

export const load = async () => {
  const [access, keys] = await Promise.all([api.access(), api.keys()]);
  return { access, keys };
};

const families = (list) => list.join(", ").replace(/, ([^,]*)$/, " and $1");

export const view = ({ page }) => {
  const h = pageHead({ title: "API access", desc: "One address and your own key for every tool, in OpenAI or Anthropic format.",
    actions: html`${updatedNote(page)}${button({ label: "New key", icon: "plus", variant: "primary", action: "api-new-key" })}` });
  if (page.status === "loading") return html`${h}${skeletonPanels(2)}`;
  if (page.status === "error") return html`${h}${panel({ body: errorState({}) })}`;
  const { access } = page.data;
  const keys = page.data.keys.filter((k) => k.status !== "revoked"); // revoking deletes a key (an older server still lists it)
  const fams = access.chat_completions_families;
  const tools = toolSnippets(serverOf(access));
  const t = state.ui.tool || "pi"; const tool = tools[t];
  return html`${h}
  <div class="stack-lg">
    ${access.has_models === false ? alert({ tone: "warn", title: "No models yet", body: "Connect an account in the desktop app, or ask your group to share one.", actions: html`<a class="btn btn-sm" href="/download">Get the desktop app</a>` }) : ""}
    ${panel({ title: "Endpoint", icon: "plug", body: html`<div class="stack">${copyable(access.base_url, "Copy base URL")}
      <p class="faint text-sm">Register it as <b>OpenAI Responses</b> for every model${fams.length ? ` except ${families(fams)}` : ""}. Claude keeps its thinking between turns, and tool calls work the same for all models. Claude Code uses the Anthropic setting below instead.</p>
      ${fams.length ? html`<ul class="text-sm">${fams.map((x) => html`<li>Use chat completions for ${x}.</li>`)}</ul>` : ""}
      <p class="faint text-sm">The model list at <code>GET /v1/models</code> is served by KeyConnect with provider-prefixed ids such as <code>anthropic/claude-sonnet-4-5</code>. A bare id works when exactly one provider has it. The list follows your group's accounts and new releases within the hour, so tools that read it stay current on their own. pi does not read it unless you use the KeyConnect pi package: its <code>models.json</code> lists models by hand, so add new ids there yourself.</p></div>` })}
    ${panel({ title: "Your API keys", sub: "Shown once when created. Revoking deletes a key you no longer use.", icon: "key", flush: true, body: table({ caption: "Your API keys", columns: [
      { label: "Name", key: "name" }, { label: "Key", render: (k) => html`<code>${k.prefix}…</code>` }, { label: "Models", key: "models" },
      { label: "Last used", filter: "date", value: (k) => (k.last_used_at ? Date.parse(k.last_used_at) : null), render: (k) => (k.last_used_at ? ago(k.last_used_at) : "Never") },
      { label: "Status", filter: "choice", value: (k) => (k.status === "suspended" ? "Suspended" : "Active"), render: (k) => (k.status === "suspended" ? badge("Suspended", "warn", "clock") : quiet("Active")) },
      { label: "", align: "right", render: (k) => button({ label: "Revoke", size: "sm", variant: "ghost-danger", action: "api-revoke", attrs: `data-id="${k.id}"` }) },
    ], rows: keys }) })}
    ${panel({ title: "Set up a tool", sub: "Copy this into the tool yourself. KeyConnect never edits files on your computer.", icon: "terminal-2", body: html`<div class="stack-lg">
      ${segmented(Object.entries(tools).map(([id, x]) => ({ id, label: x.name })), t, "api-tool", "Tool")}
      ${snippetBlock(tool.where, tool.code)}
      ${t === "pi" ? html`<p class="text-sm">${tool.login}</p>
        ${snippetBlock(tool.env.where, tool.env.code)}
        <p class="faint text-sm">Alternative: add the models by hand. Use only one of them, the package or this block.</p>
        ${snippetBlock(tool.manual.where, tool.manual.code)}
        ${fams.length ? html`<ul class="text-sm">${fams.map((x) => html`<li>Use chat completions for ${x}.</li>`)}</ul>` : ""}
        <p class="faint text-sm">Using the KeyConnect pi package? Remove an older <code>keyconnect</code> entry from models.json (it clashes with the package's <code>keyconnect</code> provider) and start a new conversation after switching.</p>` : ""}
      ${alert({ tone: "info", title: "Keep the key out of files", body: "Put the key in the KEYCONNECT_API_KEY environment variable or your password manager, not in a shared config." })}</div>` })}
  </div>`;
};

/** New key: name first, then the full key exactly once. The secret lives only in this dialog's state. */
const newKeyModal = () => {
  const c = state.ui.newKey || {};
  if (c.secret) {
    return modal({ title: "Key created", body: html`<div class="stack">
      ${alert({ tone: "ok", title: c.name, body: "Copy it now, it won't be shown again." })}${copyable(c.secret, "Copy key")}</div>`,
      foot: button({ label: "Done", variant: "primary", action: "api-key-done" }) });
  }
  return modal({ title: "New key", body: html`<form id="new-key-form" data-form="api-create-key" class="stack">
      ${field({ id: "key-name", label: "Name", hint: "Where you use it, for example laptop or ci.", error: c.error, control: input({ id: "key-name", value: c.name || "", invalid: !!c.error, attrs: 'maxlength="64" autocomplete="off"' }) })}</form>`,
    foot: html`${button({ label: "Cancel", action: "close-overlay" })}${button({ label: c.pending ? "Creating…" : "Create key", variant: "primary", type: "submit", disabled: c.pending, attrs: 'form="new-key-form"' })}` });
};

/** Revoke = delete, so it asks first. `state.ui.revoke` = { id, name, pending }. */
const revokeModal = () => {
  const r = state.ui.revoke;
  return modal({ title: "Revoke key", body: html`<p>Revoke key <b>${r.name}</b>? Tools using it stop working immediately.</p>`,
    foot: html`${button({ label: "Cancel", action: "close-overlay" })}${button({ label: r.pending ? "Revoking…" : "Revoke key", variant: "danger", action: "api-revoke-confirm", disabled: r.pending })}` });
};

export const actions = {
  "api-tool": (el) => { state.ui.tool = el.dataset.value; render(); },
  "api-new-key": () => {
    state.ui.newKey = {};
    // closing the dialog in any way drops the secret and reloads the list (prefix only from then on)
    openOverlay(newKeyModal, () => { const created = state.ui.newKey?.secret; state.ui.newKey = null; if (created) reload(); });
  },
  "api-create-key": async (form) => {
    // one key per submit: Enter, a click and a double click all land here; ignore them while a request is in flight
    if (!state.ui.newKey || state.ui.newKey.pending || state.ui.newKey.secret) return;
    const name = form.querySelector("#key-name").value.trim();
    if (!name) { state.ui.newKey = { error: "Enter a name." }; render(); return; }
    state.ui.newKey = { name, pending: true }; render();
    try {
      const k = await api.createKey(name);
      state.ui.newKey = { name: k.name, secret: k.secret };
    } catch (e) {
      state.ui.newKey = { name, error: e.code === "keyconnect_group_required" ? "Your account needs exactly one group." : e.status === 409 ? "You already have a key with this name." : e.status === 429 ? "Too many new keys. Try again in an hour." : "Could not create the key. Try again." };
    }
    if (state.ui.newKey) render(); // not when the dialog was closed meanwhile
  },
  "api-key-done": () => closeOverlay(),
  "api-revoke": (el) => {
    const key = state.page.data.keys.find((k) => k.id === el.dataset.id);
    state.ui.revoke = { id: key.id, name: key.name };
    openOverlay(revokeModal, () => { state.ui.revoke = null; });
  },
  "api-revoke-confirm": async () => {
    const r = state.ui.revoke;
    if (!r || r.pending) return;
    r.pending = true; render();
    try { await api.revokeKey(r.id); } catch {
      closeOverlay();
      toast("Could not revoke the key", `${r.name} still works. Nothing was changed; try again.`, "alert-triangle"); return;
    }
    closeOverlay();
    toast("Key revoked", `${r.name} no longer works and is deleted.`, "circle-x");
    reload();
  },
};
