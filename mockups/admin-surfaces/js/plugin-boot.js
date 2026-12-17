// Plugin bootstrap (classic script in <head>, external for the CSP, design C6).
// 1. Realm admins only see this page inside the real LiteLLM admin site: opened on its own it goes there
//    (?standalone keeps the bare page for quick checks).
// 2. LiteLLM sizes the plugin iframe to the window minus its top bar but clips it under its banners, so 100vh is
//    taller than what shows. The visible height comes from an IntersectionObserver (it reports the frame's rect
//    clipped by the embedding page) and drives --vis-h, so both scroll areas end where the frame stops showing.
(() => {
  if (window.top === window && !new URLSearchParams(location.search).has("standalone")) {
    location.replace("http://localhost:4611/ui/");
    return;
  }
  const probe = document.createElement("div");
  probe.style.cssText = "position:fixed;inset:0;pointer-events:none;visibility:hidden";
  const set = (h) => document.documentElement.style.setProperty("--vis-h", `${Math.floor(h)}px`);
  const steps = Array.from({ length: 201 }, (_, i) => i / 200);
  new IntersectionObserver(([e]) => set(e.intersectionRect.height || innerHeight), { threshold: steps }).observe(probe);
  addEventListener("DOMContentLoaded", () => document.body.appendChild(probe));
})();
