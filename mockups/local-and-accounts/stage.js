// Renders each <template> once in dark and once in light, with a "Changes" column (data-cut: "before|after" pairs).
const rows = document.getElementById("rows");
for (const t of document.querySelectorAll("template")) {
  const cut = t.dataset.cut.split(";").map((p) => p.split("|"));
  const row = document.createElement("section"); row.className = "trow";
  row.innerHTML = `<header><span class="badge${t.dataset.tag === "Approved" ? " accent" : ""}"><span class="step">${t.dataset.n}</span> ${t.dataset.tag}</span><h2>${t.dataset.title}</h2></header>
    <div class="pair"><div class="themed" data-theme="dark"><span class="tlabel">Dark</span></div><div class="themed" data-theme="light"><span class="tlabel">Light</span></div>
    <div class="cuts"><span class="tlabel">Changes</span>${cut.map(([was, now]) => `<div class="cut"><s>${was}</s><span>${now}</span></div>`).join("")}</div></div>`;
  for (const box of row.querySelectorAll(".themed")) box.append(t.content.cloneNode(true));
  rows.append(row);
}
fetch("vendor/icons.svg").then((r) => r.text()).then((svg) => { const d = document.createElement("div"); d.hidden = true; d.innerHTML = svg; document.body.prepend(d); });
// A1 "Use it" fills the address; A2 "Clear address" empties it. Both leave the field editable.
document.addEventListener("click", (e) => {
  const use = e.target.closest("[data-use]");
  if (use) { const f = use.closest(".setup-body").querySelector("[data-addr]"); f.value = "https://kc.localhost:8443"; f.focus(); }
  const clear = e.target.closest("[data-clear]");
  if (clear) { const f = clear.parentElement.querySelector("[data-addr]"); f.value = ""; f.focus(); }
  const seg = e.target.closest(".seg button"); if (seg) seg.parentElement.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === seg)));
});
