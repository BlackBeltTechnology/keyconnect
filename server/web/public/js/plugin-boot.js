// Plugin bootstrap (classic script in <head>, external for the CSP), from the approved mock (js/plugin-boot.js).
// 1. Realm admins only use this page inside the LiteLLM admin site: opened on its own it goes there (same host;
//    ?standalone keeps the bare page for checks).
// 2. LiteLLM sizes the plugin iframe to the window minus its top bar but clips it under its banners, so 100vh is taller
//    than what shows. An IntersectionObserver reports the frame's rect clipped by the embedding page and drives --vis-h,
//    so the sidebar and the page end where the frame stops showing (design D7 layout).
// 3. Theme: the frame is on LiteLLM's origin, so it follows LiteLLM's own light/dark switch (design D8).
(() => {
  if (window.top === window && !new URLSearchParams(location.search).has("standalone")) {
    location.replace("/ui/");
    return;
  }
  // A claim LiteLLM posts before the page module has loaded is kept for it (same check as app.js).
  addEventListener("message", (e) => {
    if (e.source === window.parent && e.origin === location.origin && e.data && e.data.type === "litellm-auth"
      && typeof e.data.session_claim === "string") window.__kcClaim = e.data.session_claim;
  });
  const root = document.documentElement;
  const themeOf = () => {
    try {
      const top = window.parent.document.documentElement;
      if (window.parent !== window) {
        const dark = top.classList.contains("dark") || top.dataset.theme === "dark" || top.style.colorScheme === "dark";
        return dark ? "dark" : "light";
      }
    } catch (e) { /* not same-origin: fall back below */ }
    const pref = localStorage.getItem("kc-theme-pref") || "system";
    return pref !== "system" ? pref : matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  };
  const apply = () => { root.dataset.theme = themeOf(); };
  apply();
  try {
    if (window.parent !== window) {
      const top = window.parent.document.documentElement;
      new MutationObserver(apply).observe(top, { attributes: true, attributeFilter: ["class", "data-theme", "style"] });
    }
  } catch (e) { /* ignore */ }
  addEventListener("storage", apply);
  const probe = document.createElement("div");
  probe.style.cssText = "position:fixed;inset:0;pointer-events:none;visibility:hidden";
  const set = (h) => root.style.setProperty("--vis-h", `${Math.floor(h)}px`);
  const steps = Array.from({ length: 201 }, (_, i) => i / 200);
  new IntersectionObserver(([e]) => set(e.intersectionRect.height || innerHeight), { threshold: steps }).observe(probe);
  addEventListener("DOMContentLoaded", () => document.body.appendChild(probe));
})();
