// Quiet page refresh: patch the live DOM to match a freshly rendered tree instead of replacing it, so element
// identity, focus, scroll position and mounted charts survive. Children are matched by position; a node of
// another type or tag is replaced. Chart elements (`data-kc-chart`) are kept whole and reported to `onChart`
// (old element, new element), which hands the new values to the chart already drawn there (lib/charts.js).

const isChart = (n) => n.nodeType === 1 && n.hasAttribute("data-kc-chart") && n.getAttribute("data-kc-chart") !== "empty";
// `data-island`: another renderer (React, plugin/kit.js) owns the content; only the same island matches it.
const island = (n) => n.getAttribute("data-island");
const same = (a, b) => a.nodeType === b.nodeType && (a.nodeType !== 1 || (a.tagName === b.tagName && isChart(a) === isChart(b) && island(a) === island(b)));

function syncAttrs(from, to, skip) {
  for (const { name } of [...from.attributes]) if (name !== skip && !to.hasAttribute(name)) from.removeAttribute(name);
  for (const { name, value } of [...to.attributes]) if (name !== skip && from.getAttribute(name) !== value) from.setAttribute(name, value);
}

/** Patches `from`'s children to match `to`'s (`to` may be a fragment; its nodes are moved, not cloned). */
export function morphChildren(from, to, onChart = () => {}) {
  const olds = [...from.childNodes], news = [...to.childNodes];
  news.forEach((n, i) => {
    const o = olds[i];
    if (!o) { from.appendChild(n); return; }
    if (!same(o, n)) { from.replaceChild(n, o); return; }
    if (o.nodeType !== 1) { if (o.nodeValue !== n.nodeValue) o.nodeValue = n.nodeValue; return; }
    if (isChart(o)) { syncAttrs(o, n, "id"); onChart(o, n); return; } // the old id stays: the drawn chart is bound to it
    syncAttrs(o, n);
    if (island(o) == null) morphChildren(o, n, onChart);
  });
  olds.slice(news.length).forEach((o) => o.remove());
}
