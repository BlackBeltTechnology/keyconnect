// Places the React parts of a metrics page (metrics/index.jsx) into `<div data-island="<name>">` after every draw of the page.
// `parts`: name -> props. A part that is no longer on the page is released, with what was chosen in it.
const nodes = {};
export function placeMetrics(parts) {
  const slotOf = (name) => document.querySelector(`[data-island="${name}"]`);
  for (const name of Object.keys(nodes)) if (!slotOf(name)) { const node = nodes[name]; delete nodes[name]; import("../metrics/index.jsx").then((m) => m.remove(node)); }
  for (const [name, props] of Object.entries(parts)) {
    const slot = slotOf(name);
    if (!slot) continue;
    const node = (nodes[name] ??= Object.assign(document.createElement("div"), { className: "island" }));
    if (node.parentNode !== slot) slot.replaceChildren(node);
    import("../metrics/index.jsx").then((m) => nodes[name] === node && m.draw(name, node, props));
  }
}
