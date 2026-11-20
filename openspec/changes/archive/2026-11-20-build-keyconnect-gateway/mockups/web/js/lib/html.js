// Minimal safe templating: interpolations are escaped unless wrapped in raw().
// Arrays are joined, null/undefined/false render as nothing. Mirrors JSX semantics so
// components port 1:1 to React later.
const RAW = Symbol("raw");
export const raw = (s) => ({ [RAW]: true, value: String(s) });
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const render = (v) => {
  if (v === null || v === undefined || v === false) return "";
  if (Array.isArray(v)) return v.map(render).join("");
  if (typeof v === "object" && v[RAW]) return v.value;
  return esc(v);
};
export const html = (strings, ...vals) => raw(strings.reduce((out, s, i) => out + s + (i < vals.length ? render(vals[i]) : ""), ""));
export const toString = (tpl) => render(tpl);
export const cls = (...xs) => xs.filter(Boolean).join(" ");
