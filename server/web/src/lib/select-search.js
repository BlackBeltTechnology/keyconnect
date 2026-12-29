// Every dropdown has a search field: a `<select>` opens select-search.jsx instead of the browser's own list. That part
// (React, shadcn/ui) loads after the page, or with the first dropdown opened.
let part = null;
const load = () => (part ??= import("./select-search.jsx"));
let ready = null;
load().then((m) => { ready = m; });

const field = (e) => { const el = e.target.closest?.("select"); return el && !el.disabled && !el.multiple ? el : null; };
const show = (e, query) => { const el = field(e); if (!el) return; e.preventDefault(); if (ready) ready.open(el, query); else load().then((m) => m.open(el, query)); };

document.addEventListener("mousedown", (e) => { if (e.button === 0) show(e); }, true);
// phones open their own list on a tap; a finger that moved was scrolling
let start = null;
const at = (e) => [e.changedTouches[0].clientX, e.changedTouches[0].clientY];
document.addEventListener("touchstart", (e) => { start = at(e); }, { capture: true, passive: true });
document.addEventListener("touchend", (e) => { const [x, y] = at(e); if (e.cancelable && start && Math.hypot(x - start[0], y - start[1]) < 10) show(e); }, { capture: true, passive: false });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && ready?.isOpen()) { e.preventDefault(); e.stopImmediatePropagation(); ready.dismiss(); return; } // closes the list, not the dialog around it
  if (!field(e) || e.ctrlKey || e.metaKey) return;
  if (["Enter", " ", "ArrowDown", "ArrowUp"].includes(e.key)) show(e);
  else if (e.key.length === 1) show(e, e.key);
}, true);
