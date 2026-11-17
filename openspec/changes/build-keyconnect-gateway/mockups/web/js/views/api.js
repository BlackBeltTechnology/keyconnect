// Web client "API access": the one place tools connect. Endpoint, personal API keys, copy-only setup
// snippets per tool. KeyConnect never writes tool config files; tools that read /v1/models stay current.
import { html } from "../lib/html.js";
import { icon, button, panel, pageHead, table, copyable, badge, alert, segmented } from "../components/ui.js";
import { keys } from "../data/mock.js";
import { state, render, toast } from "../app.js";

const BASE = "https://keyconnect.example.com/v1";
const ago = (m) => (m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`);
const TOOLS = {
  pi: { name: "pi", where: "~/.pi/agent/models.json (model ids from /v1/models)", code: `{
  "providers": {
    "keyconnect": {
      "baseUrl": "${BASE}",
      "apiKey": "$KEYCONNECT_API_KEY",
      "api": "openai-responses",
      "models": [{ "id": "claude-sonnet-5-5" }, { "id": "gpt-6.1-sol" }, { "id": "glm-5.3" }]
    }
  }
}` },
  claude: { name: "Claude Code", where: "Shell profile or the tool's settings", code: `export ANTHROPIC_BASE_URL=${BASE.replace("/v1", "")}
export ANTHROPIC_AUTH_TOKEN=$KEYCONNECT_API_KEY` },
  codex: { name: "Codex", where: "~/.codex/config.toml", code: `[model_providers.keyconnect]
name = "KeyConnect"
base_url = "${BASE}"
env_key = "KEYCONNECT_API_KEY"
wire_api = "responses"` },
  sdk: { name: "OpenAI SDK", where: "Your code (Responses API)", code: `client = OpenAI(base_url="${BASE}", api_key=os.environ["KEYCONNECT_API_KEY"])\nclient.responses.create(model="claude-sonnet-5-5", input="Hello")` },
};

export const apiAccess = () => {
  const t = state.ui.tool || "pi"; const tool = TOOLS[t];
  return html`${pageHead({ title: "API access", desc: "Every tool connects to KeyConnect like any other provider: one address, your own key. OpenAI and Anthropic formats both work.",
    actions: button({ label: "New key", icon: "plus", variant: "primary", action: "api-new-key" }) })}
  <div class="stack-lg">
    ${panel({ title: "Endpoint", icon: "plug", body: html`<div class="stack">${copyable(BASE, "Copy base URL")}
      <p class="faint" style="font-size:var(--text-sm)">Register it as <b>OpenAI Responses</b> for every model. Claude keeps its thinking between turns, and tool calls work the same for all models. Claude Code uses the Anthropic setting below instead. The model list at <code>/v1/models</code> follows your group's accounts and new releases within the hour, so tools that read it stay current on their own.</p></div>` })}
    ${panel({ title: "Your API keys", sub: "Shown once when created. Revoke a key you no longer use.", icon: "key", flush: true, body: table({ caption: "Your API keys", columns: [
      { label: "Name", key: "name" }, { label: "Key", render: (k) => html`<code>${k.prefix}…</code>` }, { label: "Models", key: "scope" },
      { label: "Last used", render: (k) => ago(k.lastUsedMin) },
      { label: "Status", render: (k) => (k.status === "active" ? badge("Active", "ok") : badge("Revoked")) },
      { label: "", align: "right", render: (k) => (k.status === "active" ? button({ label: "Revoke", size: "sm", variant: "ghost", action: "api-revoke", attrs: `data-name="${k.name}"` }) : "") },
    ], rows: keys }) })}
    ${panel({ title: "Set up a tool", sub: "Copy this into the tool yourself. KeyConnect never edits files on your computer.", icon: "terminal-2", body: html`<div class="stack-lg">
      ${segmented(Object.entries(TOOLS).map(([id, x]) => ({ id, label: x.name })), t, "api-tool", "Tool")}
      <div class="stack" style="gap:var(--space-2)"><div class="row-between"><span class="faint" style="font-size:var(--text-sm)">${icon("file-text", "icon-sm")} ${tool.where}</span>
        ${button({ label: "Copy", icon: "copy", size: "sm", action: "copy", attrs: `data-copy="${tool.code.replace(/"/g, "&quot;")}"` })}</div>
        <pre class="code">${tool.code}</pre></div>
      ${alert({ tone: "info", title: "Keep the key out of files", body: "Put the key in the KEYCONNECT_API_KEY environment variable or your password manager, not in a shared config." })}</div>` })}
  </div>`;
};

export const actions = {
  "api-tool": (el) => { state.ui.tool = el.dataset.value; render(); },
  "api-new-key": () => toast("Key created", "sk-kc-Q4n8… Copy it now, it won't be shown again.", "key"),
  "api-revoke": (el) => toast("Key revoked", `${el.dataset.name} stops working within a minute.`, "circle-x"),
};
