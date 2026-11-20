// Theme bootstrap (classic script, loaded in <head> before first paint): applies the saved theme preference so the
// page does not flash the wrong theme. External file, not inline, so the CSP can forbid inline script (design C6).
(() => {
  const pref = localStorage.getItem("kc-theme-pref") || "system";
  const sys = matchMedia("(prefers-contrast: more)").matches ? "contrast" : matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  document.documentElement.dataset.theme = pref === "system" ? sys : pref;
})();
