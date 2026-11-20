// Chart layer. Time series use uPlot (fast canvas time-series renderer), themed from CSS tokens.
// Views call chart(spec) while rendering; mountCharts() builds them after the DOM is set.
import uPlot from "../../vendor/uplot/uPlot.esm.js";
import { html, raw } from "./html.js";

let pending = [];
let live = [];
let seq = 0;

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const vizColors = () => [1, 2, 3, 4, 5, 6].map((i) => css(`--viz-${i}`));
const alpha = (c, a) => (c.startsWith("hsl(") && !c.includes("/") ? c.replace(/\)$/, ` / ${a})`) : c);

/** spec: { kind:'line'|'area'|'stacked'|'bars', x:number[] (unix s), series:[{label, data, color?}], unit?, height? , fmt? } */
export function chart(spec) {
  const id = `c${++seq}`;
  pending.push({ id, spec });
  return html`<div class="chart ${spec.height && spec.height < 160 ? "chart-sm" : ""}" id="${id}" role="img"
    aria-label="${spec.aria || spec.series.map((s) => s.label).join(", ")}"></div>
    ${spec.legend === false ? "" : html`<div class="legend">${spec.series.map((s, i) => html`<span><i style="background:${s.color || `var(--viz-${(i % 6) + 1})`}"></i>${s.label}</span>`)}</div>`}`;
}

export function destroyCharts() { live.forEach((u) => u.destroy()); live = []; }

export function mountCharts() {
  const colors = vizColors();
  const grid = css("--viz-grid"), muted = css("--text-muted"), font = `11px ${css("--font-mono")}`;
  for (const { id, spec } of pending) {
    const el = document.getElementById(id);
    if (!el) continue;
    const width = Math.max(240, el.clientWidth);
    const height = spec.height || 220;
    const fmt = spec.fmt || ((v) => v);
    const stacked = spec.kind === "stacked";
    let data = [spec.x, ...spec.series.map((s) => s.data)];
    if (stacked) {
      const acc = new Array(spec.x.length).fill(0);
      data = [spec.x, ...spec.series.map((s) => s.data.map((v, i) => (acc[i] += v)))];
    }
    const series = [{}, ...spec.series.map((s, i) => {
      const color = s.color ? css(s.color.replace(/^var\((.*)\)$/, "$1")) || s.color : colors[i % colors.length];
      const base = { label: s.label, stroke: color, width: 1.5, points: { show: false }, value: (u, v) => (v == null ? "-" : fmt(v)) };
      if (spec.kind === "area" || stacked) base.fill = alpha(color, stacked ? 0.35 : 0.16);
      if (spec.kind === "bars") { base.paths = uPlot.paths.bars({ size: [0.7, 40] }); base.fill = alpha(color, 0.8); base.width = 0; }
      if (s.dash) base.dash = [4, 4];
      return base;
    })];
    if (stacked) {
      // cumulative bands: draw the largest first so lower bands stay visible on top
      const s = series.slice(1).reverse(), d = data.slice(1).reverse();
      series.splice(1, s.length, ...s); data = [data[0], ...d];
    }
    const opts = {
      width, height, series,
      legend: { show: false },
      cursor: { points: { size: 6 }, drag: { x: true, y: false } },
      scales: { x: { time: true }, y: { range: (u, min, max) => [0, max * 1.12 || 1] } },
      axes: [
        { stroke: muted, grid: { stroke: grid, width: 1 }, ticks: { show: false }, font },
        { stroke: muted, grid: { stroke: grid, width: 1 }, ticks: { show: false }, font, size: 56, values: (u, vals) => vals.map((v) => fmt(v)) },
      ],
      plugins: [tooltip(spec, fmt)],
    };
    const u = new uPlot(opts, data, el);
    live.push(u);
  }
  pending = [];
}

function tooltip(spec, fmt) {
  let tip;
  return {
    hooks: {
      init: (u) => { tip = document.createElement("div"); tip.className = "u-tooltip"; tip.style.display = "none"; u.over.appendChild(tip); },
      setCursor: (u) => {
        const { left, top, idx } = u.cursor;
        if (idx == null || left < 0) { tip.style.display = "none"; return; }
        const t = new Date(u.data[0][idx] * 1000);
        const rows = spec.series.map((s) => `<div>${s.label}: <b class="num">${fmt(s.data[idx])}</b></div>`).join("");
        tip.innerHTML = `<div class="faint">${t.toLocaleString("en-GB", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}</div>${rows}`;
        tip.style.display = "block";
        const x = Math.min(left + 12, u.over.clientWidth - tip.offsetWidth - 4);
        tip.style.left = `${x}px`; tip.style.top = `${Math.max(0, top - 10)}px`;
      },
    },
  };
}

/** Semi-circle gauge, pure SVG (data viz, not an icon). value 0..100 */
export function gauge(value, { label = "", thresholds = [75, 90] } = {}) {
  const v = Math.max(0, Math.min(100, value));
  const color = v >= thresholds[1] ? "var(--danger)" : v >= thresholds[0] ? "var(--warn)" : "var(--ok)";
  const r = 40, c = Math.PI * r, off = c * (1 - v / 100);
  return html`<div class="gauge" role="img" aria-label="${label} ${Math.round(v)} percent">
    <svg viewBox="0 0 100 58" aria-hidden="true">
      <path d="M10 52 A40 40 0 0 1 90 52" fill="none" stroke="var(--surface-3)" stroke-width="9" stroke-linecap="round"/>
      <path d="M10 52 A40 40 0 0 1 90 52" fill="none" stroke="${color}" stroke-width="9" stroke-linecap="round"
        stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}"/>
    </svg><div class="gauge-value">${Math.round(v)}%</div></div>`;
}

/** Scatter plot, pure SVG with token colours. points: [{x,y,label,highlight}] */
export function scatter(points, { xLabel, yLabel, xFmt = (v) => v, yFmt = (v) => v, logX = false, height = 300 } = {}) {
  const W = 640, H = height, P = { l: 52, r: 16, t: 14, b: 40 };
  const tx = (v) => (logX ? Math.log10(v) : v);
  const xs = points.map((p) => tx(p.x)), ys = points.map((p) => p.y);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(0, ...ys), y1 = Math.max(...ys) * 1.1;
  const sx = (v) => P.l + ((tx(v) - x0) / (x1 - x0 || 1)) * (W - P.l - P.r);
  const sy = (v) => H - P.b - ((v - y0) / (y1 - y0 || 1)) * (H - P.t - P.b);
  const yt = [0, 0.25, 0.5, 0.75, 1].map((f) => y0 + f * (y1 - y0));
  const xt = [0, 0.25, 0.5, 0.75, 1].map((f) => x0 + f * (x1 - x0)).map((v) => (logX ? 10 ** v : v));
  return html`<div class="scatter-wrap"><svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${yLabel} versus ${xLabel}">
    ${yt.map((v) => html`<line x1="${P.l}" x2="${W - P.r}" y1="${sy(v)}" y2="${sy(v)}" stroke="var(--viz-grid)"/>
      <text x="${P.l - 8}" y="${sy(v) + 4}" text-anchor="end" font-size="11" fill="var(--text-muted)" font-family="var(--font-mono)">${yFmt(v)}</text>`)}
    ${xt.map((v) => html`<text x="${sx(v)}" y="${H - P.b + 18}" text-anchor="middle" font-size="11" fill="var(--text-muted)" font-family="var(--font-mono)">${xFmt(v)}</text>`)}
    <text x="${(W + P.l) / 2}" y="${H - 6}" text-anchor="middle" font-size="11" fill="var(--text-muted)">${xLabel}</text>
    <text x="12" y="${(H - P.b) / 2}" text-anchor="middle" font-size="11" fill="var(--text-muted)" transform="rotate(-90 12 ${(H - P.b) / 2})">${yLabel}</text>
    ${points.map((p) => html`<g><circle cx="${sx(p.x)}" cy="${sy(p.y)}" r="${p.highlight ? 6 : 4.5}" fill="${p.highlight ? "var(--accent)" : "var(--viz-2)"}"
        fill-opacity="${p.highlight ? 1 : 0.75}" stroke="var(--surface)" stroke-width="1.5"><title>${p.label}</title></circle>
      ${p.highlight || p.labelAlways ? html`<text x="${sx(p.x) + 8}" y="${sy(p.y) - 7}" font-size="11" fill="var(--text)">${p.label}</text>` : ""}</g>`)}
  </svg></div>`;
}

/** Horizontal bar list (HTML) for top-N breakdowns. */
export function barList(rows, { fmt = (v) => v } = {}) {
  const max = Math.max(...rows.map((r) => r.value), 1);
  return html`<div class="stack" style="gap:var(--space-2)">${rows.map((r, i) => html`
    <div><div class="row-between" style="font-size:var(--text-sm)"><span>${r.label}</span><span class="num muted">${fmt(r.value)}</span></div>
    <div class="quota-track" style="height:6px"><div class="quota-seg" style="width:${(r.value / max) * 100}%;background:var(--viz-${(i % 6) + 1})"></div></div></div>`)}</div>`;
}

export const _raw = raw;
