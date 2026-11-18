// "API access": the one place tools connect. Endpoint, personal API keys, copy-only setup snippets per tool.
// KeyConnect never writes tool config files; tools that read /v1/models stay current. Ported from mockups/web/js/views/api.js.
import { html } from "../lib/html.js";
import { icon, button, panel, pageHead, table, copyable, badge, alert, segmented, skeletonPanels, errorState, modal, field, input } from "../components/ui.js";
import { api } from "../api/client.js";
import { state, render, load as reload, toast, openOverlay, closeOverlay, ago } from "../app.js";

/** Copy-only snippets. `server` is https://<domain> (no /v1, no trailing slash); model ids are provider-prefixed. */
export function toolSnippets(server) {
  const base = `${server}/v1`;
  return {
    pi: { name: "pi", where: "~/.pi/agent/models.json (model ids from /v1/models)", code: `{
  "providers": {
    "keyconnect": {
      "baseUrl": "${base}",
      "apiKey": "$KEYCONNECT_API_KEY",
      "api": "openai-responses",
      "models": [{ "id": "anthropic/claude-sonnet-4-5" }, { "id": "openai/gpt-5.1" }]
    }
  }
}` },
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

export const serverOf = (access) => access.base_url.replace(/\/v1\/?$/, "");

export const load = async () => {
  const [access, keys] = await Promise.all([api.access(), api.keys()]);
  return { access, keys };
};

const families = (list) => list.join(", ").replace(/, ([^,]*)$/, " and $1");

export const view = ({ page }) => {
  const h = pageHead({ title: "API access", desc: "Every tool connects to KeyConnect like any other provider: one address, your own key. OpenAI and Anthropic formats both work.",
    actions: button({ label: "New key", icon: "plus", variant: "primary", action: "api-new-key" }) });
  if (page.status === "loading") return html`${h}${skeletonPanels(2)}`;
  if (page.status === "error") return html`${h}${panel({ body: errorState({}) })}`;
  const { access, keys } = page.data;
  const fams = access.chat_completions_families;
  const tools = toolSnippets(serverOf(access));
  const t = state.ui.tool || "pi"; const tool = tools[t];
  return html`${h}
  <div class="stack-lg">
    ${panel({ title: "Endpoint", icon: "plug", body: html`<div class="stack">${copyable(access.base_url, "Copy base URL")}
      <p class="faint text-sm">Register it as <b>OpenAI Responses</b> for every model${fams.length ? ` except ${families(fams)}` : ""}. Claude keeps its thinking between turns, and tool calls work the same for all models. Claude Code uses the Anthropic setting below instead.</p>
      ${fams.length ? html`<ul class="text-sm">${fams.map((x) => html`<li>Use chat completions for ${x}.</li>`)}</ul>` : ""}
      <p class="faint text-sm">The model list at <code>GET /v1/models</code> is served by KeyConnect with provider-prefixed ids such as <code>anthropic/claude-sonnet-4-5</code>. A bare id works when exactly one provider has it. The list follows your group's accounts and new releases within the hour, so tools that read it stay current on their own.</p></div>` })}
    ${panel({ title: "Your API keys", sub: "Shown once when created. Revoke a key you no longer use.", icon: "key", flush: true, body: table({ caption: "Your API keys", columns: [
      { label: "Name", key: "name" }, { label: "Key", render: (k) => html`<code>${k.prefix}…</code>` }, { label: "Models", key: "models" },
      { label: "Last used", render: (k) => (k.last_used_at ? ago(k.last_used_at) : "Never") },
      { label: "Status", render: (k) => (k.status === "active" ? badge("Active", "ok", "circle-check") : k.status === "suspended" ? badge("Suspended", "warn", "clock") : badge("Revoked", "", "circle-x")) },
      { label: "", align: "right", render: (k) => (k.status === "active" ? button({ label: "Revoke", size: "sm", variant: "ghost", action: "api-revoke", attrs: `data-id="${k.id}" data-name="${k.name}"` }) : "") },
    ], rows: keys }) })}
    ${panel({ title: "Set up a tool", sub: "Copy this into the tool yourself. KeyConnect never edits files on your computer.", icon: "terminal-2", body: html`<div class="stack-lg">
      ${segmented(Object.entries(tools).map(([id, x]) => ({ id, label: x.name })), t, "api-tool", "Tool")}
      <div class="stack gap-2"><div class="row-between"><span class="faint text-sm">${icon("file-text", "icon-sm")} ${tool.where}</span>
        ${button({ label: "Copy", icon: "copy", size: "sm", action: "copy", attrs: `data-copy="${tool.code.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;")}"` })}</div>
        <pre class="code">${tool.code}</pre></div>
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
    foot: html`${button({ label: "Cancel", action: "close-overlay" })}${button({ label: "Create key", variant: "primary", type: "submit", attrs: 'form="new-key-form"' })}` });
};

export const actions = {
  "api-tool": (el) => { state.ui.tool = el.dataset.value; render(); },
  "api-new-key": () => {
    state.ui.newKey = {};
    // closing the dialog in any way drops the secret and reloads the list (prefix only from then on)
    openOverlay(newKeyModal, () => { const created = state.ui.newKey?.secret; state.ui.newKey = null; if (created) reload(); });
  },
  "api-create-key": async (form) => {
    const name = form.querySelector("#key-name").value.trim();
    if (!name) { state.ui.newKey = { error: "Enter a name." }; render(); return; }
    try {
      const k = await api.createKey(name);
      state.ui.newKey = { name: k.name, secret: k.secret };
    } catch (e) {
      state.ui.newKey = { name, error: e.code === "keyconnect_group_required" ? "Your account needs exactly one group." : e.status === 429 ? "Too many new keys. Try again in an hour." : "Could not create the key. Try again." };
    }
    render();
  },
  "api-key-done": () => closeOverlay(),
  "api-revoke": async (el) => {
    const { id, name } = el.dataset;
    try { await api.revokeKey(id); } catch {
      toast("Could not revoke the key", `${name} still works. Nothing was changed; try again.`, "alert-triangle"); return;
    }
    toast("Key revoked", `${name} stops working within a minute.`, "circle-x");
    reload();
  },
};
