// Sign-in (the only public page) and Home (first dashboard tab: the desktop app download).
// Installers are identical for every server: no domain or group is baked in; the app gets both from the API
// through a one-time "Open in app" code.
import { html } from "../lib/html.js";
import { icon, button, panel, segmented, pageHead } from "../components/ui.js";
import { me } from "../data/mock.js";
import { state, render, toast } from "../app.js";

const VERSION = "0.9.0";
const PLATFORMS = {
  mac: { name: "macOS", icon: "brand-apple", req: "macOS 12+, Apple silicon and Intel", files: [["Universal .dmg", `KeyConnect-${VERSION}-universal.dmg`, "14.2 MB"]] },
  windows: { name: "Windows", icon: "brand-windows", req: "Windows 10 or 11", files: [["x64 .msi", `KeyConnect-${VERSION}-x64.msi`, "9.8 MB"], ["ARM64 .msi", `KeyConnect-${VERSION}-arm64.msi`, "9.6 MB"]] },
  linux: { name: "Linux", icon: "terminal-2", req: "x64 and ARM64", files: [["AppImage", `KeyConnect-${VERSION}-x86_64.AppImage`, "16.4 MB"], [".deb", `keyconnect_${VERSION}_amd64.deb`, "10.1 MB"], [".rpm", `keyconnect-${VERSION}.x86_64.rpm`, "10.3 MB"]] },
};
export const detectOS = () => {
  const ua = (navigator.userAgentData?.platform || navigator.platform || navigator.userAgent || "").toLowerCase();
  return ua.includes("win") ? "windows" : ua.includes("linux") || ua.includes("x11") ? "linux" : "mac";
};

/* ---------------- landing: the public page ---------------- */
const step = (n, title, body) => html`<li class="lp-step"><span class="lp-num" aria-hidden="true">${n}</span><div><h3>${title}</h3><p>${body}</p></div></li>`;
const feat = (ic, title, body) => html`<div class="lp-feat">${icon(ic)}<h3>${title}</h3><p>${body}</p></div>`;

export const landing = () => {
  const inn = state.signedIn;
  const cta = inn ? button({ label: "Open dashboard", icon: "arrow-right", variant: "primary", href: "#/home" }) : button({ label: "Sign in", icon: "login", variant: "primary", action: "sign-in" });
  return html`<div class="lp">
  <header class="lp-nav"><div class="lp-wrap lp-nav-in">
    <a class="brand" href="#/"><span class="brand-mark">${icon("key", "icon-sm")}</span>KeyConnect</a>
    <nav aria-label="Page" class="lp-links"><button type="button" class="lp-linkbtn" data-action="lp-jump" data-target="how">How it works</button><button type="button" class="lp-linkbtn" data-action="lp-jump" data-target="why">Why KeyConnect</button></nav>
    ${inn ? button({ label: "Dashboard", size: "sm", href: "#/home" }) : button({ label: "Sign in", size: "sm", action: "sign-in" })}
  </div></header>
  <main id="main">
    <section class="lp-wrap lp-hero">
      <div class="lp-hero-copy">
        <h1>One team. Every AI subscription.</h1>
        <p class="lp-lead">KeyConnect pools the Claude, ChatGPT and Copilot plans your team already pays for. Owners decide how much to share, everyone else asks, and every tool connects through one endpoint.</p>
        <div class="lp-cta">${cta}<button type="button" class="lp-linkbtn lp-more" data-action="lp-jump" data-target="how">How it works</button></div>
        <p class="lp-note">${icon("lock", "icon-sm")}Self-hosted. Company sign-in with Keycloak.</p>
      </div>
      <figure class="lp-shot"><img class="only-dark" src="assets/app-dark.png" width="400" height="680" alt="The KeyConnect desktop app listing your accounts, how much of each is free, and who it is shared with"><img class="only-light" src="assets/app-light.png" width="400" height="680" alt="The KeyConnect desktop app listing your accounts, how much of each is free, and who it is shared with"></figure>
    </section>
    <section class="lp-wrap lp-section" id="how" aria-labelledby="how-h">
      <h2 id="how-h">How it works</h2>
      <ol class="lp-steps">
        ${step(1, "Connect", "Sign in to a subscription or paste an API key in the desktop app. The login stays on your server.")}
        ${step(2, "Share", "Give your group a percentage of each window, or grant one person more when they ask.")}
        ${step(3, "Use", "Point pi, Claude Code, Codex or any SDK at one address. Requests go to whichever account has room.")}
      </ol>
    </section>
    <section class="lp-wrap lp-section" id="why" aria-labelledby="why-h">
      <h2 id="why-h">Why KeyConnect</h2>
      <div class="lp-feats">
        ${feat("gauge", "Quota aware", "Live window usage from each provider. Requests move to another account before one runs dry.")}
        ${feat("users-group", "Isolated groups", "Each group sees only its own people and accounts. Admins see everything.")}
        ${feat("shield-lock", "Yours to run", "Runs on your infrastructure behind your company sign-in. Credentials are encrypted and never leave it.")}
      </div>
    </section>
    <section class="lp-wrap lp-final">
      <h2>Already on a team that uses KeyConnect?</h2>
      <p>Sign in to get the desktop app and see your group's usage.</p>
      ${cta}
    </section>
  </main>
  <footer class="lp-wrap lp-foot"><span>KeyConnect 0.9.0</span><span>Self-hosted gateway for shared AI subscriptions</span></footer>
</div>`;
};

/* ---------------- home: app download ---------------- */
export function home() {
  const os = state.ui.os || detectOS(); const p = PLATFORMS[os];
  return html`${pageHead({ title: `Hi ${me.name.split(" ")[0]}`, desc: "Get the KeyConnect app to connect your accounts, ask for a share and answer requests. Metrics are in the tabs on the left." })}
  ${panel({ title: "Desktop app", sub: `Version ${VERSION} · ${p.req}`, actions: segmented(Object.entries(PLATFORMS).map(([id, x]) => ({ id, label: x.name })), os, "dl-os", "Operating system"),
    body: html`<div class="stack">
      <div class="row wrap" style="gap:var(--space-3)">
        ${button({ label: `Download for ${p.name}`, icon: "download", variant: "primary", action: "download", attrs: `data-file="${p.files[0][1]}"` })}
        ${button({ label: "Open in app", icon: "external-link", action: "open-app" })}
        ${p.files.slice(1).map(([label, file, size]) => button({ label: `${label} (${size})`, size: "sm", variant: "ghost", action: "download", attrs: `data-file="${file}"` }))}
      </div>
      <p class="muted" style="font-size:var(--text-sm)">After installing, click Open in app. It signs the app in as you with a one-time code; no password or server address to type.</p>
    </div>` })}`;
}

export const actions = {
  "lp-jump": (el) => { document.getElementById(el.dataset.target)?.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); },
  "sign-in": () => { state.signedIn = true; localStorage.setItem("kc-signed-in", "1"); location.hash = "#/home"; render(); },
  "dl-os": (el) => { state.ui.os = el.dataset.value; render(); },
  download: (el) => toast("Download started", el.dataset.file, "download"),
  "open-app": () => toast("Opening KeyConnect", "One-time code sent to the app. It expires in 60 seconds.", "external-link"),
};
