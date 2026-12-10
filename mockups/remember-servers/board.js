// Board: each <template> holds [data-side="current"] and [data-side="proposed"]; rendered side by side with a
// "Changes" column from data-cut ("n|was|now" items split by "^", n = ring number). Theme from ?theme= or the bar.
const rows = document.getElementById("rows");
const esc = (s = "") => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
for (const t of document.querySelectorAll("template")) {
  const cut = t.dataset.cut.split("^").map((p) => p.split("|"));
  const row = document.createElement("section"); row.className = "trow"; row.id = t.dataset.n;
  row.innerHTML = `<header><span class="badge accent"><span class="step">${t.dataset.n}</span> Proposed</span><h2>${esc(t.dataset.title)}</h2><a href="#${t.dataset.n}" class="hint">#${t.dataset.n}</a></header>
    <div class="pair"><div class="pane themed" data-side="current"><span class="tlabel"><b>Current</b> (shipped today)</span></div>
    <div class="pane themed" data-side="proposed"><span class="tlabel"><b>Proposed</b></span></div>
    <div class="cuts"><span class="tlabel">Changes</span>${cut.map(([n, was, now]) => `<div class="cut"><s>${esc(was)}</s><span>${n ? `<span class="n">${n}</span>` : ""}${esc(now)}</span></div>`).join("")}</div></div>`;
  for (const side of ["current", "proposed"]) {
    const src = t.content.querySelector(`[data-side="${side}"]`);
    row.querySelector(`.pane[data-side="${side}"]`).append(...[...src.cloneNode(true).childNodes]);
  }
  rows.append(row);
}
fetch("vendor/icons.svg").then((r) => r.text()).then((svg) => { const d = document.createElement("div"); d.hidden = true; d.innerHTML = svg; document.body.prepend(d); });

const setTheme = (th) => {
  document.documentElement.dataset.theme = th;
  document.querySelectorAll(".themed").forEach((p) => { p.dataset.theme = th; });
  document.querySelectorAll("#theme button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.t === th)));
};
setTheme(new URLSearchParams(location.search).get("theme") || "dark");
document.getElementById("rings").addEventListener("change", (e) => document.body.classList.toggle("no-rings", !e.target.checked));

document.addEventListener("click", (e) => {
  const th = e.target.closest("#theme button"); if (th) return setTheme(th.dataset.t);
  const clear = e.target.closest("[data-clear]");
  if (clear) { const f = clear.parentElement.querySelector("input"); f.value = ""; f.focus(); f.dispatchEvent(new Event("input", { bubbles: true })); }
  const seg = e.target.closest(".window .seg button"); if (seg) seg.parentElement.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === seg)));
});
// Continue is disabled only while the field is empty (desktop-client "Change server only on purpose").
document.addEventListener("input", (e) => {
  const f = e.target.closest("[data-addr]"); if (!f) return;
  const go = f.closest(".setup").querySelector("[data-go]"); if (go) go.disabled = !f.value.trim();
});
