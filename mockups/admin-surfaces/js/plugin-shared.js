// Add a provider shared with all groups (design D30, mock): pick a provider (search, sign-ins, API keys, the whole
// catalogue), then its form; a sign-in continues at the provider. Also signs a shared account in again.
import { html } from "./lib/html.js";
import { icon, button, field, input, modal, alert } from "./components/ui.js";
import { openOverlay, refreshOverlay, closeOverlay, render, toast } from "./kit.js";
import { ACCOUNTS, PROVIDERS, AUDIT } from "./data.js";
import { PROVIDER_STATE } from "./plugin-data.js";

const log = (action, subject, before, after) => AUDIT.unshift({ t: "Just now", actor: "Ben Okafor", source: "LiteLLM plugin", group: "realm", action, subject, before, after });

const SIGN_IN = [["anthropic", "Claude", "An"], ["chatgpt", "ChatGPT", "Ch"], ["copilot", "GitHub Copilot", "Gh"], ["gemini", "Gemini", "Ge"], ["kimi", "Kimi", "Ki"]]
  .map(([id, name, short]) => ({ id, name, short, login: true }));
const DEVICE_CODE = new Set(["copilot", "chatgpt", "kimi"]); // a code to enter; the others: paste the address
const POPULAR = ["Anthropic API", "OpenAI API", "DeepSeek", "Mistral", "OpenRouter", "Google AI Studio", "xAI", "Groq", "Azure", "Amazon Bedrock", "Z.ai GLM", "Moonshot"];
// The server's catalogue (accounts/generated.py on LiteLLM's provider list, plus the hand-written definitions).
const NAMES = [...POPULAR, "Abliteration", "AI21", "AssemblyAI", "Azure AI Foundry", "Baseten", "BigModel (Zhipu AI)", "Bytez", "Cerebras", "Chutes", "Clarifai", "Cloudflare", "Codestral", "Cognition",
  "Cohere", "CometAPI", "CoralBricks", "Cortecs", "DashScope", "Databricks", "DataRobot", "DeepInfra", "Docker Model Runner", "Eden AI", "Empower", "Fal AI", "Featherless AI", "Fireworks AI", "FriendliAI",
  "Galadriel", "GigaChat", "GitHub Models", "GradientAI", "Helicone", "Heroku", "Hostinger Router", "Hugging Face", "Hyperbolic", "Inception", "Kyma API", "Lambda AI", "Lemonade", "LibertAI", "LiteLLM Proxy",
  "Llamafile", "LM Studio", "Maritalk", "Meta Llama", "MiniMax", "ModelScope", "Morph", "NanoGPT", "Nebius", "NLP Cloud", "Novita", "Nscale", "NVIDIA NIM", "Ollama", "OpenInfer", "Oracle Cloud (OCI)", "OVHcloud",
  "Parasail", "Perplexity", "Petals", "Poe", "Predibase", "PublicAI", "QwenCloud", "Reka", "Replicate", "SageMaker", "SambaNova", "Scaleway", "Snowflake", "StreamLake", "Synthetic", "Tencent", "Together AI",
  "Triton", "v0", "Vercel AI Gateway", "Vertex AI", "vLLM", "VolcEngine", "Weights & Biases", "watsonx"];
const KNOWN = { "DeepSeek": "deepseek", "OpenAI API": "openai", "Z.ai GLM": "glm" };
const slug = (n) => KNOWN[n] || n.toLowerCase().replace(/[^a-z0-9]+/g, "_");
const short = (n) => PROVIDERS[slug(n)]?.short || n.replace(/[^A-Za-z0-9]/g, "").slice(0, 2);
const KEYS = NAMES.map((name) => ({ id: slug(name), name, short: short(name) }));
const CUSTOM = { id: "custom", name: "Other (OpenAI-compatible)", short: "+", custom: true };
const byId = (id, login) => (id === "custom" ? CUSTOM : (login ? SIGN_IN : KEYS).find((p) => p.id === id));
const URL_FIELD = { "azure": "Endpoint", "ollama": "Server address", "vllm": "Server address", "lm_studio": "Server address", "custom": "Base URL" };
const TOTAL = SIGN_IN.length + KEYS.length;

let s = null; // { step, q, all, p, v: field values, err }
const start = () => ({ step: "pick", q: "", all: false, p: null, v: {}, err: "" });
const val = (k, d = "") => s.v[k] ?? d;

const tile = (p) => { const n = ACCOUNTS.filter((a) => a.shared && a.provider === p.id && !!p.login === (a.plan !== "metered")).length;
  return html`<button type="button" data-action="spPick" data-id="${p.id}" data-role="${p.login ? "login" : "key"}"><span class="provider-logo" aria-hidden="true">${p.short}</span><span class="pick-name">${p.name}${n ? html`<small>${n} shared now</small>` : ""}</span></button>`; };
const group = (id, title, note, list) => (list.length ? html`<section class="pick-group" aria-labelledby="${id}"><h3 class="text-sm" id="${id}">${title}${note ? html` <span class="muted">${note}</span>` : ""}</h3><div class="provider-pick">${list.map(tile)}</div></section>` : "");

function pick() {
  const q = s.q.trim().toLowerCase(), hit = (p) => p.name.toLowerCase().includes(q);
  const logins = SIGN_IN.filter(hit), sorted = [...KEYS].sort((a, b) => a.name.localeCompare(b.name, "en", { sensitivity: "base" }));
  const keys = q ? sorted.filter(hit) : s.all ? sorted : KEYS.slice(0, POPULAR.length);
  const none = !logins.length && !keys.length;
  return modal({ wide: true, title: "Add a provider shared with all groups", body: html`
    <div class="search-in">${icon("search", "icon-sm")}<input class="input" id="sp-q" type="search" autocomplete="off" placeholder="Search ${TOTAL} providers" aria-label="Search providers" value="${s.q}" data-input="spSearch"></div>
    <p class="sr-only" role="status">${q ? `${logins.length + keys.length} providers match` : ""}</p>
    ${none ? html`<p class="muted text-sm mt-4">No provider matches "${s.q.trim()}". Most others work as an OpenAI-compatible endpoint.</p>` : ""}
    ${group("sp-g-login", "Sign in with an account", "Claude, ChatGPT and other plans", logins)}
    ${group("sp-g-key", "Use an API key", q || s.all ? "" : "most used", [...keys, CUSTOM])}
    ${q || s.all ? "" : html`<div class="mt-4">${button({ label: `Show all ${TOTAL} providers`, size: "sm", variant: "ghost", action: "spAll" })}</div>`}` });
}

const chosen = () => html`<div class="picked"><span class="provider-logo" aria-hidden="true">${s.p.short}</span><div class="grow"><b>${s.p.name}</b><small class="muted">${s.p.login ? "Sign in with an account" : "API key"}</small></div>${button({ label: "Change", size: "sm", variant: "ghost", icon: "chevron-left", action: "spBack" })}</div>`;
const text = (k, label, o = {}) => field({ id: `sp-${k}`, label, hint: o.hint, optional: o.optional, control: input({ id: `sp-${k}`, type: o.type || "text", value: val(k, o.value), placeholder: o.placeholder, attrs: `data-input="spField" data-g="${k}" autocomplete="off" ${o.attrs || ""}` }) });
const capChoice = (what) => field({ id: "sp-cap", label: "Each group may use", hint: "An even split by default. Change it per group in the provider's caps later.",
  control: html`<select class="select" id="sp-cap" data-change="spField" data-g="cap">${[["even", `An even share (a third of ${what} each)`], ["50", "Up to half each"], ["none", "No cap"]].map(([v, l]) => html`<option value="${v}" ${val("cap", "even") === v ? "selected" : ""}>${l}</option>`)}</select>` });

function form() {
  const p = s.p, example = p.login ? `Company ${p.name}` : p.custom ? "Company gateway" : `Company ${p.name} key`;
  const name = text("name", "Name", { optional: true, placeholder: example, hint: `Shown in the list and to every group. Empty: "${p.custom ? "Custom" : p.name} (shared)".`, attrs: 'maxlength="40"' });
  return modal({ title: "Add a provider shared with all groups", body: html`${chosen()}
    ${s.err ? html`<div class="mt-4">${alert({ tone: "danger", body: s.err })}</div>` : ""}
    <div class="stack mt-4">${name}${p.login ? html`${capChoice("its limits")}
      ${alert({ tone: "warn", title: `Check ${p.name}'s terms first`, body: `Many plans are for one person. Sharing one with the whole company may get it blocked. Continue only if your agreement with ${p.name} allows it.` })}
      <p class="muted text-sm">KeyConnect renews the sign-in by itself. If ${p.name} ever ends it, every realm admin is told and any of them can sign in again here.</p>`
    : html`${URL_FIELD[p.id] ? text("url", URL_FIELD[p.id], { placeholder: "https://", hint: p.custom ? "The address your provider gives for OpenAI-compatible tools, usually ending in /v1." : "" }) : ""}
      ${p.id === "amazon_bedrock" ? html`${text("region", "Region", { placeholder: "eu-central-1" })}${text("keyid", "Access key ID")}` : ""}
      ${text("key", p.id === "amazon_bedrock" ? "Secret access key" : "API key", { type: "password", hint: "Checked with one call, stored encrypted, never shown again." })}
      ${text("budget", "Weekly budget in dollars", { value: "200", attrs: 'inputmode="decimal"' })}${capChoice("the budget")}`}</div>`,
    foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${button({ label: p.login ? `Sign in to ${p.name}` : "Check and add", variant: "primary", action: "sharedAddOk" })}` });
}

const signIn = () => modal({ title: `${s.relogin ? "Sign in again" : "Sign in"} to ${s.p.name}`, body: DEVICE_CODE.has(s.p.id) ? html`
  <p class="text-sm">Open the sign-in page in a new tab and enter this code.</p>
  <div class="copyable copy-wrap mt-2"><code tabindex="0" class="secret">KQ7M-4TZP</code>${button({ label: "Copy", size: "sm", action: "inert" })}</div>
  <p class="mt-2">${button({ label: "Open the sign-in page", icon: "external-link", action: "spSigned" })}</p>
  <p class="muted text-sm mt-2">This window continues by itself when you are done.</p>`
  : html`<ol class="stack text-sm"><li>${button({ label: "Open the sign-in page", icon: "external-link", size: "sm", action: "inert" })} It opens in a new tab.</li>
    <li>After you sign in, the browser shows an address that does not load. Copy it from the address bar.</li></ol>
    ${text("back", "Paste the address you end up on", { placeholder: "http://localhost/callback?code=…" })}
    ${s.err ? html`<p class="field-error" role="alert">${s.err}</p>` : ""}`,
  foot: html`${button({ label: "Cancel", variant: "ghost", action: "close-overlay" })}${DEVICE_CODE.has(s.p.id) ? "" : button({ label: "Connect", variant: "primary", action: "spSigned" })}` });

const view = () => ({ pick, form, signIn })[s.step]();
const show = (step) => { if (step) s.step = step; refreshOverlay(view); };
const focus = (sel) => document.querySelector(`#overlay-root ${sel}`)?.focus();

const uniqueName = () => val("name").trim() || `${s.p.custom ? "Custom" : s.p.name} (shared)`;
function add() {
  const p = s.p, name = uniqueName(), id = `a-shared-${ACCOUNTS.length}`;
  if (!PROVIDERS[p.id]) PROVIDERS[p.id] = { name: p.name, short: p.short };
  PROVIDER_STATE[p.id] ||= { paused: false };
  const cap = { 50: 50, none: 100 }[val("cap", "even")], groupCap = cap ? { platform: cap, design: cap, data: cap } : null;
  if (p.login) ACCOUNTS.push({ ...ACCOUNTS.find((a) => a.id === "a-shared-chatgpt"), id, name, provider: p.id, tier: "Team plan", models: [], status: "active", failingSince: undefined, renewed: "just now", groupCap, groupSpent: {},
    windows: [{ name: "5-hour", used: 0, resetIn: 300 }, { name: "Weekly", used: 0, resetIn: 60 * 168 }] });
  else { const budget = Number(val("budget", "200")) || 200;
    ACCOUNTS.push({ ...ACCOUNTS.find((a) => a.id === "a-shared-deepseek"), id, name, provider: p.id, tier: `$${budget} per week`, budget, keyEnd: val("key").slice(-4), price: p.id === "deepseek" ? { in: 0.27, out: 1.1 } : null, models: [], inflight: 0, spent7d: 0, groupCap, groupSpent: {} }); }
  log("Shared provider added", p.login ? `${name} · signed in` : `${name} · key ends ${val("key").slice(-4)}`, "", "shared with all groups"); closeOverlay();
  toast(`${name} is shared with all groups.`);
}

export const sharedActions = {
  sharedAdd: () => { s = start(); openOverlay(view); focus("#sp-q"); },
  spSearch: (el) => { s.q = el.value; show(); },
  spAll: () => { s.all = true; show(); focus("#sp-q"); },
  spPick: (el) => { s.p = byId(el.dataset.id, el.dataset.role === "login"); s.err = ""; show("form"); focus("#sp-name"); },
  spBack: () => { s.err = ""; show("pick"); focus("#sp-q"); },
  spField: (el) => { s.v[el.dataset.g] = el.value; },
  sharedAddOk: () => { // account-name rules (server/api accounts/naming): 1-40 characters, unique regardless of case
    const name = uniqueName(), dup = ACCOUNTS.find((a) => a.shared && a.name.toLowerCase() === name.toLowerCase());
    s.err = dup ? `You already have an account named '${dup.name}'.` : s.p.login ? "" : URL_FIELD[s.p.id] && !val("url").trim() ? `Enter the ${URL_FIELD[s.p.id].toLowerCase()}.` : !val("key") ? "Enter the API key." : "";
    if (s.err) return show();
    if (s.p.login) return show("signIn");
    add(); },
  spSigned: () => {
    if (!DEVICE_CODE.has(s.p.id) && !val("back").trim()) { s.err = "Paste the address first."; return show(); }
    if (!s.relogin) return add();
    const a = ACCOUNTS.find((x) => x.id === s.relogin); a.status = "active"; a.renewed = "just now"; delete a.failingSince;
    log("Shared provider signed in again", a.name, "sign-in expired", "active"); closeOverlay(); toast(`${a.name} works again for every group.`); },
  sharedRelogin: (el) => { const a = ACCOUNTS.find((x) => x.id === el.dataset.id); s = { ...start(), step: "signIn", p: byId(a.provider, true), relogin: a.id }; openOverlay(view); },
};
