// Every table of the pages that are not in React: components/ui.js `table()` writes a plain table and notes its columns and
// rows here; `placeTables()` (after every draw) puts the sortable, filterable one (tables.jsx) in its place. A table keeps its
// sort and filters while its page is drawn again, and forgets them when it leaves the page.
const specs = new Map(), nodes = new Map();
let part = null, ready = null;
export const note = (spec) => { specs.set(spec.caption, spec); return `table:${spec.caption}`; };

export function placeTables() {
  const slots = [...document.querySelectorAll('[data-island^="table:"]')];
  if (slots.length && !ready) { (part ??= import("./tables.jsx")).then((m) => { ready = m; placeTables(); }); return; }
  const here = new Set();
  for (const slot of slots) {
    const name = slot.dataset.island.slice(6), spec = specs.get(name);
    if (!spec) continue;
    here.add(name);
    let node = nodes.get(name);
    if (!node) { node = Object.assign(document.createElement("div"), { className: "island" }); nodes.set(name, node); }
    ready.draw(node, spec);
    if (node.parentNode !== slot) slot.replaceChildren(node);
  }
  for (const [name, node] of nodes) if (!here.has(name)) { ready.remove(node); nodes.delete(name); specs.delete(name); }
}
