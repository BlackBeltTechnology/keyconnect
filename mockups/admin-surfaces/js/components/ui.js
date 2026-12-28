// Reusable UI components. Each is a pure function (props) => template, matching the
// React component it becomes in the live app (see ui-contract.md "Component inventory").
import { html, cls } from "../lib/html.js";
import { initials } from "../lib/format.js";

export const icon = (name, extra = "") => html`<svg class="${cls("icon", extra)}" aria-hidden="true"><use href="vendor/icons.svg#i-${name}"/></svg>`;

export const button = ({ label, icon: ic, variant = "", size = "", action, href, attrs = "", disabled, title, type = "button" }) => {
  const c = cls("btn", variant && `btn-${variant}`, size && `btn-${size}`, !label && "btn-icon");
  const inner = html`${ic ? icon(ic, size === "sm" ? "icon-sm" : "") : ""}${label ? html`<span>${label}</span>` : ""}`;
  const aria = !label && title ? html` aria-label="${title}"` : "";
  if (href) return html`<a class="${c}" href="${href}"${aria} title="${title || ""}">${inner}</a>`;
  return html`<button type="${type}" class="${c}" ${action ? html`data-action="${action}"` : ""} ${disabled ? "disabled" : ""}${aria} title="${title || ""}" ${html([attrs])}>${inner}</button>`;
};


export const badge = (text, tone = "", ic) => html`<span class="${cls("badge", tone && `badge-${tone}`)}">${ic ? icon(ic) : ""}${text}</span>`;

const STATUS = {
  active: ["Active", "ok", "circle-check"], healthy: ["Healthy", "ok", "circle-check"], ok: ["OK", "ok", "circle-check"],
  expiring: ["Expiring soon", "warn", "hourglass"], refresh_failing: ["Refresh failing", "warn", "refresh-alert"],
  needs_reauth: ["Needs re-login", "danger", "alert-triangle"], disabled: ["Disabled", "", "circle-x"], cooldown: ["Cooldown", "warn", "clock"],
  revoked: ["Revoked", "danger", "circle-x"], expired: ["Expired", "", "clock"], passed: ["Passed", "ok", "circle-check"],
  failed: ["Failed", "danger", "circle-x"], pending: ["Pending", "info", "hourglass"], running: ["Running", "info", "refresh"],
  degraded: ["Degraded", "warn", "alert-triangle"], down: ["Down", "danger", "circle-x"],
  needs_login: ["Needs login", "danger", "alert-triangle"], paused: ["Paused", "warn", "clock"], admin_disabled: ["Disabled by admin", "", "circle-x"],
  removed: ["Removed", "", "circle-x"],
};
export const quiet = (text, dot = true) => html`<span class="${dot ? "quiet-state" : "quiet-state plain"}">${text}</span>`;
export const status = (key) => { if (key === "active") return quiet("Active");
  const [t, tone, ic] = STATUS[key] || [key, "", "info-circle"]; return badge(t, tone, ic); };

export const planBadge = (plan) => ({
  subscription_window: badge("Subscription windows", "", "clock"),
  subscription_requests: badge("Monthly requests", "", "calendar"),
  metered: badge("Pay per token", "", "coins"),
  prepaid: badge("Prepaid balance", "", "wallet"),
  rate_limited: badge("Rate limited", "", "gauge"),
  unlimited: badge("Unlimited", "", "bolt"),
}[plan]);

export const avatar = (name, small) => html`<span class="${cls("avatar", small && "avatar-sm")}" aria-hidden="true">${initials(name)}</span>`;
/** Provider marks (LobeHub, MIT, vendor/providers.svg), one colour; the first letters when a provider has none. */
const MARKS = new Set("ai21 amazon_bedrock anthropic anthropic_api assemblyai azure azure_ai_foundry baseten bigmodel_zhipu_ai cerebras chatgpt chutes cloudflare codestral cognition cohere cometapi copilot dashscope deepinfra deepseek fal_ai featherless featherless_ai fireworks_ai friendli friendliai gemini github_models glm google_ai_studio groq hugging_face huggingface hyperbolic inception kimi lambda_ai lm_studio meta_llama minimax mistral modelscope moonshot morph nebius nlp_cloud novita nvidia nvidia_nim ollama openai openai_api openrouter parasail perplexity poe qwen qwencloud reka replicate sagemaker sambanova snowflake stepfun streamlake tencent together together_ai v0 vercel vercel_ai_gateway vertex_ai vertexai vllm volcengine wandb watsonx weights_biases xai zai".split(" "));
export const providerMark = (id, short = "") => html`<span class="provider-logo" aria-hidden="true">${MARKS.has(id) ? html`<svg><use href="vendor/providers.svg#p-${id}"/></svg>` : short}</span>`;
export const providerLogo = (p) => providerMark(p.id, p.short);

export const panel = ({ title, sub, actions, body, foot, flush, icon: ic, id, span }) => html`
  <section class="${cls("panel", span)}" ${id ? html`id="${id}"` : ""} aria-label="${title || ""}">
    ${title ? html`<header class="panel-head"><div><h3>${ic ? icon(ic, "icon-sm") : ""}${title}</h3>${sub ? html`<div class="panel-sub">${sub}</div>` : ""}</div>
      ${actions ? html`<div class="row">${actions}</div>` : ""}</header>` : ""}
    <div class="${cls("panel-body", flush && "flush")}">${body}</div>
    ${foot ? html`<footer class="panel-foot">${foot}</footer>` : ""}
  </section>`;

export const stat = ({ label, value, unit, delta, deltaTone, sub, help }) => html`
  <div class="stat"><span class="stat-label">${label}${help ? html`<span title="${help}" class="faint">${icon("info-circle", "icon-sm")}</span>` : ""}</span>
  <span class="stat-value">${value}${unit ? html`<small>${unit}</small>` : ""}</span>
  ${delta ? html`<span class="stat-delta ${deltaTone || "muted"}">${delta}</span>` : ""}${sub ? html`<span class="stat-delta muted">${sub}</span>` : ""}</div>`;

export const statPanel = (props) => panel({ body: html`<div class="pt-4">${stat(props)}</div>` });

/** segments: [{pct, kind:'owner'|'grant'|'public'|'me'|'used'|'warn'|'danger', label}] */
export const quotaBar = ({ label, right, segments, marker, meta, aria }) => html`
  <div class="quota">${label || right ? html`<div class="quota-top"><span>${label}</span><span class="num muted">${right || ""}</span></div>` : ""}
    <div class="quota-track" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(segments.reduce((a, s) => a + s.pct, 0))}" aria-label="${aria || label || (right ? `Usage ${right}` : "Usage")}">
      ${segments.filter((s) => s.pct > 0).map((s) => html`<div class="quota-seg ${s.kind}" data-w="${Math.max(0, s.pct)}" title="${s.label || ""}"></div>`)}
      ${marker != null ? html`<div class="quota-marker" data-left="${marker}" title="Others stop here"></div>` : ""}
    </div>${meta ? html`<div class="quota-meta">${meta}</div>` : ""}</div>`;

/** Direct-labelled key under a split bar: items [{kind,label,pct}] (zero items dropped) + free remainder. */
export const quotaKey = (items, free) => html`<span class="quota-key">${items.filter((i) => i.pct > 0).map((i) => html`<span class="quota-key-item"><i class="sw ${i.kind}"></i>${i.label} <b class="num">${Math.round(i.pct)}%</b></span>`)}${free != null ? html`<span class="quota-key-item muted"><i class="sw free"></i>Free <b class="num">${Math.round(free)}%</b></span>` : ""}</span>`;

export const usageTone = (used) => (used >= 90 ? "danger" : used >= 75 ? "warn" : "used");

export const table = ({ columns, rows, empty, caption, rowMain }) => html`
  <div class="table-wrap" tabindex="0" role="region" aria-label="${caption || "Table"}"><table class="table">${caption ? html`<caption class="sr-only">${caption}</caption>` : ""}
    <thead><tr>${columns.map((c) => html`<th scope="col" class="${c.align === "right" ? "r" : ""}">${c.label}</th>`)}</tr></thead>
    <tbody>${rows.length ? rows.map((r) => html`<tr class="${rowMain ? "row-link" : ""}" ${r._href ? html`data-href="${r._href}" tabindex="0"` : ""}>${columns.map((c) => html`<td class="${c.align === "right" ? "r" : ""}" data-label="${c.labelText ?? (typeof c.label === "string" ? c.label : "")}">${c.render ? c.render(r) : r[c.key]}</td>`)}</tr>`)
      : html`<tr><td colspan="${columns.length}">${empty || emptyState({ title: "Nothing here yet" })}</td></tr>`}</tbody></table></div>`;

export const tabs = (items, current, action) => html`<div class="tabs" role="tablist">${items.map((t) => html`
  <button class="tab" role="tab" aria-selected="${String(t.id === current)}" data-action="${action}" data-value="${t.id}">${t.label}${t.count != null ? html` <span class="badge">${t.count}</span>` : ""}</button>`)}</div>`;

export const segmented = (items, current, action, label) => html`<div class="segmented" role="group" aria-label="${label || ""}">${items.map((t) => html`
  <button aria-pressed="${String(t.id === current)}" data-action="${action}" data-value="${t.id}">${t.label}</button>`)}</div>`;

export const field = ({ id, label, hint, error, control, optional }) => html`
  <div class="field"><label for="${id}">${label}${optional ? html` <span class="faint">(optional)</span>` : ""}</label>${control}
  ${hint ? html`<span class="hint" id="${id}-hint">${hint}</span>` : ""}${error ? html`<span class="error-text" id="${id}-err">${icon("alert-circle", "icon-sm")}${error}</span>` : ""}</div>`;

export const input = ({ id, value = "", placeholder = "", type = "text", invalid, mono, attrs = "" }) =>
  html`<input class="input ${mono ? "mono" : ""}" id="${id}" name="${id}" type="${type}" value="${value}" placeholder="${placeholder}" ${invalid ? html`aria-invalid="true" aria-describedby="${id}-err"` : ""} ${html([attrs])}>`;

export const select = ({ id, options, value, label }) => html`<select class="select" id="${id}" name="${id}" ${label ? html`aria-label="${label}"` : ""}>${options.map((o) => {
  const [v, l] = Array.isArray(o) ? o : [o, o];
  return html`<option value="${v}" ${v === value ? "selected" : ""}>${l}</option>`;
})}</select>`;

export const toggle = ({ id, label, checked, action }) => html`<label class="switch" for="${id}"><input type="checkbox" role="switch" id="${id}" ${checked ? "checked" : ""} ${action ? html`data-action="${action}"` : ""}><span>${label}</span></label>`;

export const alert = ({ tone = "info", title, body, actions }) => html`<div class="alert alert-${tone}" role="${tone === "danger" ? "alert" : "status"}">
  ${icon({ warn: "alert-triangle", danger: "alert-circle", info: "info-circle", ok: "circle-check" }[tone])}
  <div class="grow">${title ? html`<strong>${title}</strong>` : ""}<div>${body}</div></div>${actions ? html`<div class="row">${actions}</div>` : ""}</div>`;

/** Open asks (share requests waiting for you): the web client shows only the count; answering is desktop-only. */
export const asksNote = (n) => (n ? alert({ tone: "info", title: `${n} open ${n === 1 ? "ask" : "asks"}`, body: "Answer in the desktop app." }) : "");

export const emptyState = ({ icon: ic = "box", title, body, action }) => html`<div class="empty">${icon(ic)}<h3>${title}</h3>${body ? html`<p>${body}</p>` : ""}${action || ""}</div>`;

export const errorState = ({ title = "Could not load this view", body, retry = "retry" }) => html`<div class="empty" role="alert">${icon("alert-triangle")}<h3>${title}</h3>
  <p>${body || "The KeyConnect API did not answer within 10 seconds. Your data is safe; nothing was changed."}</p>${button({ label: "Try again", icon: "refresh", action: retry })}</div>`;

export const skeletonPanels = (n = 4) => html`<div class="grid grid-4">${Array.from({ length: n }, () => panel({ body: html`<div class="pt-4"><div class="skeleton sk-line w-40"></div><div class="skeleton sk-stat"></div></div>` }))}</div>
  <div class="grid grid-2 mt-4">${[1, 2].map(() => panel({ body: html`<div class="pt-4"><div class="skeleton sk-line w-30"></div><div class="skeleton sk-block"></div></div>` }))}</div>`;

export const kv = (pairs) => html`<dl class="kv">${pairs.map(([k, v]) => html`<dt>${k}</dt><dd>${v}</dd>`)}</dl>`;

/** Copy button. Both states are rendered up front and stacked (CSS `.btn-copy`), so the `copy` action only toggles
 * `data-copied` + aria-label/title for 1.5 s: no re-render, no layout shift, focus stays. `label` shows text ("Copy"). */
export const copyButton = ({ text, title = "Copy", label, variant = "" }) => {
  const icons = html`<span class="copy-swap" aria-hidden="true">${icon("copy", "icon-sm copy-idle")}${icon("check", "icon-sm copy-done")}</span>`;
  const labels = label ? html`<span class="copy-swap" aria-hidden="true"><span class="copy-idle">${label}</span><span class="copy-done">Copied</span></span>` : "";
  return html`<button type="button" class="${cls("btn btn-sm btn-copy", variant && `btn-${variant}`, !label && "btn-icon")}" data-action="copy" data-copy="${text}" title="${title}" aria-label="${title}">${icons}${labels}</button>`;
};

// tabindex: a long value scrolls sideways, and a scrollable region must be reachable by keyboard (axe)
export const copyable = (text, label = "Copy") => html`<div class="copyable"><code tabindex="0">${text}</code>${copyButton({ text, title: label, variant: "ghost" })}</div>`;

export const pageHead = ({ title, desc, actions }) => html`<header class="page-head"><div><h1>${title}</h1>${desc ? html`<p>${desc}</p>` : ""}</div>${actions ? html`<div class="row wrap">${actions}</div>` : ""}</header>`;

export const modal = ({ title, body, foot, wide }) => html`<div class="overlay" data-action="close-overlay"></div>
  <div class="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title" ${wide ? html`data-wide=""` : ""}>
    <header class="modal-head"><h2 id="modal-title" class="text-lg">${title}</h2>${button({ icon: "x", variant: "ghost", title: "Close", action: "close-overlay" })}</header>
    <div class="modal-body">${body}</div>${foot ? html`<footer class="modal-foot">${foot}</footer>` : ""}</div>`;

export const drawer = ({ title, sub, body, foot }) => html`<div class="overlay" data-action="close-overlay"></div>
  <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title" tabindex="-1">
    <header class="drawer-head"><div><h2 id="drawer-title" class="text-lg">${title}</h2>${sub ? html`<div class="muted text-sm">${sub}</div>` : ""}</div>
      ${button({ icon: "x", variant: "ghost", title: "Close", action: "close-overlay" })}</header>
    <div class="drawer-body" tabindex="0">${body}</div>${foot ? html`<footer class="drawer-foot">${foot}</footer>` : ""}</aside>`;

export const steps = (items, current) => html`<ol class="steps">${items.map((s, i) => html`<li data-state="${i < current ? "done" : i === current ? "current" : "todo"}" ${i === current ? html`aria-current="step"` : ""}>${s}</li>`)}</ol>`;

/** "Updated 12:04" beside Refresh on pages that refresh themselves; a failed refresh adds one quiet "Couldn't refresh." */
export const updatedNote = (page) => (page.updatedAt == null ? "" : html`<span class="muted text-xs nowrap" data-kc-updated>${page.refreshFailed ? html`<span role="status">Couldn't refresh. </span>` : ""}Updated ${new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(page.updatedAt)}</span>`);

export const timeRange = (current) => segmented([["1h", "1h"], ["24h", "24h"], ["7d", "7d"], ["30d", "30d"]].map(([id, label]) => ({ id, label })), current, "range", "Time range");

/** Provider sign-in dialog (design D32). The desktop app catches the provider's callback and this window continues by
 *  itself; `how`: "app", "wait" (opened, waiting) or "paste" (no app on this computer). */
export const signInDialog = ({ name, title, how, error, value = "", act, inputAttrs = "" }) => {
  const cancel = button({ label: "Cancel", variant: "ghost", action: "close-overlay" });
  if (how === "wait") return modal({ title, foot: cancel, body: html`<div class="signin-wait" role="status">${icon("hourglass")}<div><b>Finish in your browser</b><p class="muted text-sm">This window continues by itself.</p></div></div>
    <p class="signin-alt">Nothing opened? ${button({ label: "Paste the address instead", size: "sm", variant: "ghost", action: act.paste })}</p>` });
  if (how === "paste") return modal({ title, foot: html`${cancel}${button({ label: "Connect", variant: "primary", action: act.done })}`, body: html`
    <ol class="stack text-sm"><li>${button({ label: `Open ${name}`, icon: "external-link", size: "sm", action: "inert" })} and sign in.</li><li>The last page does not load. Copy its address.</li></ol>
    ${field({ id: "signin-url", label: "Address of the last page", error, control: input({ id: "signin-url", value, invalid: !!error, placeholder: "http://localhost/callback?code=…", attrs: `autocomplete="off" ${inputAttrs}` }) })}` });
  return modal({ title, foot: cancel, body: html`<div class="signin-app">${button({ label: `Continue with ${name}`, icon: "external-link", variant: "primary", action: act.start })}<p class="muted text-sm">Opens through the KeyConnect app.</p></div>
    <p class="signin-alt">App not installed? ${button({ label: "Paste the address instead", size: "sm", variant: "ghost", action: act.paste })}</p>` });
};
