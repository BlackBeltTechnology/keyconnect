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
  // The height is CSS (--vis-h: 100dvh, plugin.css). Only while the embedding page cuts the frame off is it set here.
  if (window.parent !== window) {
    const probe = document.createElement("div");
    probe.style.cssText = "position:fixed;inset:0;pointer-events:none;visibility:hidden";
    const steps = Array.from({ length: 201 }, (_, i) => i / 200);
    const seen = new IntersectionObserver((es) => {
      const { intersectionRect: r, boundingClientRect: b } = es[es.length - 1];
      if (r.height && r.height < b.height - 1) root.style.setProperty("--vis-h", `${Math.floor(r.height)}px`);
      else root.style.removeProperty("--vis-h");
    }, { threshold: steps });
    // The observer reports a changed share only; a resize can keep the share, so ask again after each one.
    const look = () => { seen.unobserve(probe); seen.observe(probe); };
    addEventListener("resize", look);
    addEventListener("DOMContentLoaded", () => { document.body.appendChild(probe); look(); });
  }
})();
