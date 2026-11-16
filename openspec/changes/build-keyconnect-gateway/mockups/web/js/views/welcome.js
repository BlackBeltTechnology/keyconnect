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

/* ---------------- login: the only public page ---------------- */
export const login = () => html`<div class="lg">
  <section class="lg-brand" aria-labelledby="lg-h">
    <a class="brand" href="#/"><span class="brand-mark">${icon("key", "icon-sm")}</span>KeyConnect</a>
    <div class="lg-copy">
      <h1 id="lg-h">One team. Every AI subscription.</h1>
      <p>Pool the Claude, ChatGPT and Copilot plans your team already pays for. Owners decide how much to share, everyone else asks, and every tool connects through one endpoint.</p>
    </div>
    <figure class="lg-shot" aria-hidden="true"><img class="only-dark" src="assets/app-dark.png" width="400" height="680" alt=""><img class="only-light" src="assets/app-light.png" width="400" height="680" alt=""></figure>
  </section>
  <main id="main" class="lg-form">
    <div class="lg-card stack-lg">
      <div class="stack" style="gap:var(--space-2)"><h2>Sign in</h2><p class="muted">Use your company account. You'll come back here once you're signed in.</p></div>
      ${button({ label: "Continue with company sign-in", icon: "login", variant: "primary", action: "sign-in", attrs: 'style="height:44px;width:100%"' })}
      <p class="lg-note">${icon("lock", "icon-sm")}<span>Secured by Keycloak. Your organisation may ask for a second factor.</span></p>
      <p class="faint" style="font-size:var(--text-xs)">No account? Ask your KeyConnect admin to add you to a group.</p>
    </div>
    <p class="lg-foot faint">KeyConnect 0.9.0 · Self-hosted</p>
  </main>
</div>`;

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
  "sign-in": () => { state.signedIn = true; localStorage.setItem("kc-signed-in", "1"); location.hash = "#/home"; render(); },
  "dl-os": (el) => { state.ui.os = el.dataset.value; render(); },
  download: (el) => toast("Download started", el.dataset.file, "download"),
  "open-app": () => toast("Opening KeyConnect", "One-time code sent to the app. It expires in 60 seconds.", "external-link"),
};
