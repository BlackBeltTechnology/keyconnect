export const usd = (n, d = 2) => (n >= 1000 ? `$${(n / 1000).toFixed(1)}k` : `$${n.toFixed(d)}`);
export const usdPrecise = (n) => `$${n.toFixed(n < 1 ? 3 : 2)}`;
export const tokens = (n) => {
  if (n >= 1e9) return `${(n / 1e9).toFixed(2)}B`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(1)}k`;
  return String(Math.round(n));
};
export const ctx = (n) => (n == null ? "unknown" : n >= 1e6 ? `${(n / 1e6).toFixed(n % 1e6 ? 2 : 0)}M` : `${Math.round(n / 1024)}k`);
/** "1 model", "3 models"; `many` when it is not one + "s". */
export const count = (n, one, many = `${one}s`) => `${int(n)} ${n === 1 ? one : many}`;
export const pct = (n, d = 0) => `${n.toFixed(d)}%`;
export const ms = (n) => (n >= 1000 ? `${(n / 1000).toFixed(2)} s` : `${Math.round(n)} ms`);
export const int = (n) => Math.round(n).toLocaleString("en-US");
export const duration = (exact) => {
  const mins = Math.round(exact);
  if (mins < 60) return `${mins}m`;
  const h = Math.floor(mins / 60), m = mins % 60;
  if (h < 24) return m ? `${h}h ${m}m` : `${h}h`;
  const d = Math.floor(h / 24);
  return `${d}d ${h % 24}h`;
};
export const ago = (mins) => (mins < 1 ? "just now" : `${duration(mins)} ago`);
export const initials = (name) => name.split(/\s+/).map((p) => p[0]).slice(0, 2).join("").toUpperCase();
