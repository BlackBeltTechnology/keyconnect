  const rows = document.getElementById("rows");
  for (const t of document.querySelectorAll("template")) {
    const cut = t.dataset.cut.split(";").map((p) => p.split("|"));
    const row = document.createElement("section"); row.className = "trow";
    row.innerHTML = `<header><span class="badge${t.dataset.tag === "Recommended" ? " accent" : ""}"><span class="step">${t.dataset.n}</span> ${t.dataset.tag}</span><h2>${t.dataset.title}</h2></header>
      <div class="pair"><div class="themed" data-theme="dark"><span class="tlabel">Dark</span></div><div class="themed" data-theme="light"><span class="tlabel">Light</span></div>
      <div class="cuts"><span class="tlabel">Text cut</span>${cut.map(([was, now]) => `<div class="cut"><s>${was}</s><span>${now}</span></div>`).join("")}</div></div>`;
    for (const box of row.querySelectorAll(".themed")) box.append(t.content.cloneNode(true));
    rows.append(row);
  }
  fetch("vendor/icons.svg").then((r) => r.text()).then((svg) => { const d = document.createElement("div"); d.hidden = true; d.innerHTML = svg; document.body.prepend(d); });
  document.addEventListener("input", (e) => { if (e.target.matches("[data-amt]")) e.target.closest(".field").querySelector("[data-amtv]").textContent = e.target.value + "%"; });
  document.addEventListener("click", (e) => {
    const seg = e.target.closest(".seg button"); if (seg) seg.parentElement.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === seg)));
    const pick = e.target.closest(".pick button:not([disabled])"); if (pick) pick.parentElement.querySelectorAll("button").forEach((x) => x.setAttribute("aria-checked", String(x === pick)));
  });

// Search team: filters the picker like "Search providers".
document.addEventListener("input", (e) => {
  if (!e.target.matches("[data-q]")) return;
  const q = e.target.value.trim().toLowerCase(); const sheet = e.target.closest(".sheetlike");
  let shown = 0;
  sheet.querySelectorAll("[data-pick]").forEach((b) => { const ok = (b.textContent + " " + (b.dataset.terms || "")).toLowerCase().includes(q); b.hidden = !ok; shown += ok; });
  sheet.querySelector("[data-none]").hidden = shown > 0;
});
