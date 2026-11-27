  fetch("vendor/icons.svg").then((r) => r.text()).then((svg) => { const d = document.createElement("div"); d.hidden = true; d.innerHTML = svg; document.body.prepend(d); });
  const $ = (id) => document.getElementById(id);
  $("theme").addEventListener("change", (e) => { document.documentElement.dataset.theme = e.target.value; });
  $("amt").addEventListener("input", () => { $("amtv").textContent = $("amt").value + "%"; });
  document.querySelectorAll(".seg").forEach((g) => g.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    g.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  }));
  document.querySelectorAll(".pick").forEach((g) => g.addEventListener("click", (e) => {
    const b = e.target.closest("button:not([disabled])"); if (!b) return;
    g.querySelectorAll("button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
  }));
  document.querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", () => {
    const s = document.querySelector(".mock-sheet"); s.scrollIntoView({ behavior: "smooth", block: "center" });
    s.classList.remove("flash"); void s.offsetWidth; s.classList.add("flash");
  }));
