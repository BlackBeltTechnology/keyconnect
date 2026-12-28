// Live style guide (ui-contract.md): tokens, icons and components as the surfaces really render them.
import { html, toString } from "./lib/html.js";
import { applyStyles } from "./lib/dom.js";
import { icon, button, badge, quiet, field, input, segmented, alert, providerMark } from "./components/ui.js";

const COLOURS = [["Neutrals", ["bg", "surface", "surface-2", "surface-3", "border", "border-strong", "text", "text-muted"]], ["Amber", ["accent", "accent-hover", "accent-fg", "accent-soft"]],
  ["Status", ["ok", "warn", "danger", "info"]], ["Data only", ["quota-owner", "quota-grant", "quota-public", "viz-2", "viz-3", "viz-4", "viz-5", "viz-6"]]];
const PROVIDERS = [["anthropic", "Claude"], ["chatgpt", "ChatGPT"], ["copilot", "Copilot"], ["gemini", "Gemini"], ["kimi", "Kimi"], ["deepseek", "DeepSeek"], ["mistral", "Mistral"], ["groq", "Groq"], ["azure", "Azure"], ["ollama", "Ollama"]];
const item = (ic, label, extra = "", on = false) => html`<button type="button" class="nav-link" ${on ? html`aria-current="page"` : ""}>${icon(ic, "icon-sm")}${label}${extra}</button>`;
let ids = [];

function draw() {
  const theme = document.documentElement.dataset.theme;
  const main = document.getElementById("main");
  main.innerHTML = toString(html`
  <header class="sg-head"><h1 class="brand"><span class="brand-mark">${icon("key", "icon-sm")}</span>KeyConnect style</h1>
    ${segmented([["dark", "Dark"], ["light", "Light"], ["contrast", "High contrast"]].map(([id, label]) => ({ id, label })), theme, "theme", "Theme")}</header>
  ${COLOURS.map(([title, names]) => html`<section><h2>${title}</h2><div class="sg-grid">${names.map((n) => html`<div class="sg-sw"><i data-bg="var(--${n})"></i><span>--${n}</span></div>`)}</div></section>`)}
  <section><h2>Buttons and state</h2>
    <div class="sg-row">${button({ label: "Main action", variant: "primary" })}${button({ label: "Neutral" })}${button({ label: "Quiet", variant: "ghost" })}${button({ label: "Remove", variant: "danger" })}${button({ label: "Small", size: "sm" })}${button({ icon: "x", title: "Close", variant: "ghost" })}</div>
    <div class="sg-row">${quiet("Active")}${badge("Paused", "warn", "player-pause")}${badge("Signed out", "danger", "alert-circle")}${badge("Realm admin", "accent", "shield-check")}</div></section>
  <section><h2>Sidebar and notification</h2><div class="sg-row">
    <div class="sg-nav pl-nav"><div class="brand"><span class="brand-mark">${icon("key", "icon-sm")}</span>KeyConnect</div><div class="nav-section">Setup</div>${item("users-group", "Groups", html`<span class="count">2</span>`)}${item("server", "Accounts", html`<span class="nav-count">10</span>`, true)}${item("key", "Keys")}</div>
    <div class="notices sg-card"><div class="notice"><span class="notice-ic">${icon("alert-circle")}</span><b>2 shared accounts are signed out</b>${button({ icon: "x", variant: "ghost", size: "sm", title: "Dismiss" })}<p>Groups can't use them.</p>
      <ul class="notice-list">${["Company Gemini", "Company ChatGPT"].map((n, i) => html`<li><span>${n}${i ? "" : html` <b class="notice-new">New</b>`}</span>${button({ label: "Sign in again", size: "sm" })}</li>`)}</ul></div></div></div></section>
  <section><h2>Form</h2><div class="sg-grid">${field({ id: "a", label: "Name", control: input({ id: "a", value: "Company Claude" }) })}${field({ id: "b", label: "Weekly budget", error: "Enter a number.", control: input({ id: "b", value: "lots", invalid: true }) })}</div>
    <div class="mt-4">${alert({ tone: "warn", title: "Check the terms first", body: "The provider may block a shared personal plan." })}</div></section>
  <section><h2>Provider logos</h2><div class="sg-grid">${PROVIDERS.map(([id, n]) => html`<div class="sg-ic">${providerMark(id, n.slice(0, 2))}${n}</div>`)}</div></section>
  <section><h2>Icons</h2><div class="sg-grid">${ids.map((n) => html`<div class="sg-ic">${icon(n)}${n}</div>`)}</div></section>`);
  applyStyles(main);
}
document.addEventListener("click", (e) => { const b = e.target.closest('[data-action="theme"]'); if (b) { document.documentElement.dataset.theme = b.dataset.value || b.dataset.id; draw(); } });
fetch("vendor/icons.svg").then((r) => r.text()).then((t) => { ids = [...t.matchAll(/id="i-([^"]+)"/g)].map((m) => m[1]).sort(); draw(); });
