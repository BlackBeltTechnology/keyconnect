// Keycloak login theme preview (`login`, not part of the web client: production serves it from Keycloak
// under /auth, design D14) and the web client's Desktop app download page (`download`).
// Installers are identical for every server: no domain or group is baked in. "Open in app" passes only the
// server address (keyconnect://open?server=...); the app confirms the host, then signs in with Keycloak itself.
import { html } from "../lib/html.js";
import { icon, button, segmented, field, input, panel, pageHead, table, copyable, kv, asksNote } from "../components/ui.js";
import { me, openAsks } from "../data/mock.js";
import { state, render, toast, themeButton } from "../app.js";

const VERSION = "0.9.0";
// files: [label, file name, size, updates automatically?]. files[0] is the default download for the OS.
const AUTO = true, MANUAL = false;
const PLATFORMS = {
  mac: { name: "macOS", icon: "brand-apple", req: "macOS 12+, Apple silicon and Intel", files: [["Universal .dmg", `KeyConnect-${VERSION}-universal.dmg`, "14.2 MB", AUTO]] },
  windows: { name: "Windows", icon: "brand-windows", req: "Windows 10 or 11, x64", files: [["x64 .msi", `KeyConnect-${VERSION}-x64.msi`, "9.8 MB", AUTO], ["ARM64 .msi", `KeyConnect-${VERSION}-arm64.msi`, "9.6 MB", AUTO]] },
  linux: { name: "Linux", icon: "terminal-2", req: "AppImage for x64. Other formats and ARM64 are listed below.", files: [
    ["AppImage x64", `KeyConnect-${VERSION}-x86_64.AppImage`, "16.4 MB", AUTO], ["AppImage ARM64", `KeyConnect-${VERSION}-aarch64.AppImage`, "16.1 MB", AUTO],
    [".deb x64", `keyconnect_${VERSION}_amd64.deb`, "10.1 MB", MANUAL], [".deb ARM64", `keyconnect_${VERSION}_arm64.deb`, "9.9 MB", MANUAL],
    [".rpm x64", `keyconnect-${VERSION}.x86_64.rpm`, "10.3 MB", MANUAL], [".rpm ARM64", `keyconnect-${VERSION}.aarch64.rpm`, "10.0 MB", MANUAL]] },
};
const updateNote = (auto) => (auto ? "Updates itself" : "Shows \"Update available\"; download it here");
const GPG_FPR = "7A3C 91E2 4B0D 5F68 C1A9  2E47 D803 6B5F 19C4 E2A0";
const VERIFY_CMD = "gpg --verify SHA256SUMS.asc SHA256SUMS && sha256sum --check --ignore-missing SHA256SUMS";
export const detectOS = () => {
  const ua = (navigator.userAgentData?.platform || navigator.platform || navigator.userAgent || "").toLowerCase();
  return ua.includes("win") ? "windows" : ua.includes("linux") || ua.includes("x11") ? "linux" : "mac";
};


/* ---------------- brand panel background: animated quota bars (approved) ---------------- */
const rnd = (seed) => () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
function quotaBars() {
  const r = rnd(7);
  const rows = Array.from({ length: 14 }, (_, i) => {
    const y = 40 + i * 44; const o = 20 + r() * 260, g = 30 + r() * 120, p = 20 + r() * 90; const x = 760 - (o + g + p) - r() * 140;
    const d = (r() * -9).toFixed(2), t = (7 + r() * 5).toFixed(1);
    return html`<g transform="translate(${x.toFixed(0)} ${y})"><g class="kc-bar" style="animation-duration:${t}s;animation-delay:${d}s"><rect width="${o.toFixed(0)}" height="10" rx="5" style="fill:var(--quota-owner)"/><rect x="${(o + 4).toFixed(0)}" width="${g.toFixed(0)}" height="10" rx="5" style="fill:var(--quota-grant)"/><rect x="${(o + g + 8).toFixed(0)}" width="${p.toFixed(0)}" height="10" rx="5" style="fill:var(--quota-public)"/></g></g>`;
  });
  return html`<svg class="lg-bg lg-bg-fade-left" viewBox="0 0 800 680" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">${rows}</svg>`;
}

/* ---------------- login: the only public page ---------------- */
export const login = () => html`<div class="lg">
  <section class="lg-brand" aria-labelledby="lg-h">
    ${quotaBars()}
    <span class="brand"><span class="brand-mark">${icon("key", "icon-sm")}</span>KeyConnect</span>
    <div class="lg-copy">
      <h1 id="lg-h">One team. Every AI subscription.</h1>
      <p>Pool the Claude, ChatGPT and Copilot plans your team already pays for. Owners decide how much to share, everyone else asks, and every tool connects through one endpoint.</p>
    </div>
    <figure class="lg-shot" aria-hidden="true"><img class="only-dark" src="assets/app-dark.png" width="400" height="680" alt=""><img class="only-light" src="assets/app-light.png" width="400" height="680" alt=""></figure>
  </section>
  <main id="main" class="lg-form">
    <div class="lg-tools">${themeButton()}</div>
    ${signInCard()}
    <p class="lg-foot faint">KeyConnect 0.9.0 · Self-hosted</p>
  </main>
</div>`;

/** Sign-in form. In production this card is Keycloak's own login page with a KeyConnect theme
 *  (same tokens and layout, served under /auth on the same domain), so passwords only reach Keycloak. */
function signInCard() {
  const f = state.ui.login || (state.ui.login = { step: "password", email: "", err: null, show: false });
  if (f.step === "otp") return html`<form class="lg-card stack-lg" data-form="otp" novalidate>
    <div class="stack" style="gap:var(--space-2)"><h2>Two-step verification</h2><p class="muted">Enter the 6-digit code from your authenticator app for ${f.email}.</p></div>
    ${field({ id: "otp", label: "Verification code", error: f.err, control: input({ id: "otp", placeholder: "123 456", mono: true, invalid: !!f.err, attrs: 'inputmode="numeric" autocomplete="one-time-code" maxlength="7" autofocus' }) })}
    <button type="submit" class="btn btn-primary" style="height:44px;width:100%">Verify and sign in</button>
    <div class="row-between" style="font-size:var(--text-sm)"><button type="button" class="lp-linkbtn lg-a" data-action="login-back">Use a different account</button><button type="button" class="lp-linkbtn lg-a" data-action="login-key">Use a security key</button></div>
  </form>`;
  return html`<form class="lg-card stack-lg" data-form="password" novalidate>
    <div class="stack" style="gap:var(--space-2)"><h2>Sign in</h2><p class="muted">Use your company account.</p></div>
    ${f.err ? html`<div class="alert alert-danger" role="alert">${icon("alert-circle")}<div>${f.err}</div></div>` : ""}
    <div class="stack">
      ${field({ id: "email", label: "Email", control: input({ id: "email", type: "email", value: f.email, placeholder: "you@company.com", attrs: 'autocomplete="username" required autofocus' }) })}
      <div class="field"><div class="row-between"><label for="password">Password</label><button type="button" class="lp-linkbtn lg-a" style="font-size:var(--text-xs)" data-action="login-forgot">Forgot password?</button></div>
        <div class="input-affix-end"><input class="input" id="password" name="password" type="${f.show ? "text" : "password"}" autocomplete="current-password" required>
          <button type="button" class="btn btn-ghost btn-sm btn-icon" data-action="login-show" aria-label="${f.show ? "Hide password" : "Show password"}" aria-pressed="${f.show}">${icon(f.show ? "eye-off" : "eye")}</button></div></div>
      <label class="row" style="gap:var(--space-2);font-size:var(--text-sm)"><input type="checkbox" id="remember"> Keep me signed in on this device</label>
    </div>
    <button type="submit" class="btn btn-primary" style="height:44px;width:100%">${icon("login")}<span>Sign in</span></button>
    <!-- Mockup note: the "or" divider and identity-provider buttons render only for identity providers configured in Keycloak (none configured = none shown). -->
    <div class="lg-or" role="separator"><span>or</span></div>
    <div class="stack" style="gap:var(--space-2)">
      ${button({ label: "Continue with GitHub", icon: "brand-github", action: "sign-in", attrs: 'style="width:100%"' })}
      ${button({ label: "Continue with single sign-on", icon: "shield-lock", action: "sign-in", attrs: 'style="width:100%"' })}
    </div>
    <p class="lg-note">${icon("lock", "icon-sm")}<span>Secured by Keycloak. No account? Ask your KeyConnect admin to add you to a group.</span></p>
  </form>`;
}

/** Web client page: download the desktop app (generic installers, served by this server via signed URLs). */
export const download = () => {
  const os = state.ui.os || detectOS(); const p = PLATFORMS[os];
  const all = Object.values(PLATFORMS).flatMap((x) => x.files.map(([label, file, size, auto]) => ({ os: x.name, label, file, size, auto })));
  const alt = os === "windows" ? html`<p style="font-size:var(--text-sm)">On an ARM64 PC? <a href="#/download" data-action="download" data-file="${p.files[1][1]}">Download the ARM64 .msi</a></p>`
    : os === "linux" ? html`<p style="font-size:var(--text-sm)">Need .deb, .rpm or ARM64? <a href="#/download" data-action="dl-all">See all Linux downloads</a></p>` : "";
  return html`${pageHead({ title: "Desktop app", desc: "Runs quietly in the background: notifies you about share requests and expiring logins, with quick actions for your accounts and requests. Tools connect through API access, not the app." })}
  <div class="stack-lg">${asksNote(openAsks)}<div class="grid grid-2">
    ${panel({ title: "Get the desktop app", sub: `Version ${VERSION}`, icon: "download", body: html`<div class="stack-lg">
      ${segmented(Object.entries(PLATFORMS).map(([id, x]) => ({ id, label: x.name })), os, "dl-os", "Operating system")}
      ${button({ label: `Download for ${p.name}`, icon: "download", variant: "primary", action: "download", attrs: `data-file="${p.files[0][1]}" style="height:44px;width:100%"` })}
      <p class="faint" style="font-size:var(--text-xs);margin-top:calc(-1 * var(--space-3))">${p.req}</p>${alt}
      <div class="stack" style="gap:var(--space-2)">${button({ label: "Open in app", icon: "external-link", action: "open-app", attrs: 'style="width:100%"' })}
        <p class="faint" style="font-size:var(--text-xs)">Already installed? This opens the app with this server's address. Confirm it there and sign in.</p></div></div>` })}
    ${panel({ title: "Connect to this server", sub: "Only needed if you don't use Open in app", icon: "plug", body: html`<div class="stack-lg">
      ${kv([["Server", "keyconnect.example.com"], ["Signed in as", `${me.name} · ${me.group}`], ["Updates", "From this server. macOS, Windows and AppImage update automatically; .deb and .rpm show \"Update available\" and you download it here."]])}
      ${copyable("https://keyconnect.example.com")}</div>` })}
  </div>
  ${panel({ id: "all-downloads", title: "All downloads", sub: "The same installers work for every team.", flush: true, body: table({ caption: "All installers", columns: [
    { label: "System", key: "os" }, { label: "Package", key: "label" }, { label: "File", render: (r) => html`<code>${r.file}</code>` },
    { label: "Size", key: "size", align: "right" }, { label: "Updates", render: (r) => updateNote(r.auto) },
    { label: "", align: "right", render: (r) => button({ label: "Download", icon: "download", size: "sm", action: "download", attrs: `data-file="${r.file}"` }) },
  ], rows: all }) })}
  ${panel({ title: "Verify your download", sub: "Optional. macOS and Windows installers are signed and checked by the system; Linux files are covered by a GPG-signed checksum list.", icon: "shield-check", body: html`<div class="stack-lg">
    <div class="row wrap" style="gap:var(--space-4);font-size:var(--text-sm)"><a href="#/download" data-action="download" data-file="SHA256SUMS">${icon("file-text", "icon-sm")} SHA256SUMS</a>
      <a href="#/download" data-action="download" data-file="SHA256SUMS.asc">${icon("file-text", "icon-sm")} SHA256SUMS.asc (signature)</a>
      <a href="#/download" data-action="download" data-file="keyconnect-release.asc">${icon("key", "icon-sm")} Public key</a></div>
    ${kv([["GPG key fingerprint", html`<code>${GPG_FPR}</code>`]])}
    <div class="stack" style="gap:var(--space-2)"><span class="faint" style="font-size:var(--text-sm)">In the download folder, after importing the public key:</span>${copyable(VERIFY_CMD, "Copy verify command")}</div></div>` })}</div>`;
};

/** Mock form flow: password step, then a TOTP step. Real validation happens in Keycloak. */
export function submitLogin(form) {
  const f = state.ui.login;
  if (form.dataset.form === "password") {
    const email = form.email.value.trim(), pw = form.password.value;
    f.email = email;
    if (!email || !pw) { f.err = "Enter your email and password."; render(); document.getElementById(email ? "password" : "email")?.focus(); return; }
    if (pw.length < 4) { f.err = "That email and password don't match. Check them and try again."; render(); document.getElementById("password")?.focus(); return; }
    f.err = null; f.step = "otp"; render(); document.getElementById("otp")?.focus(); return;
  }
  const code = form.otp.value.replace(/\s/g, "");
  if (!/^\d{6}$/.test(code)) { f.err = "Enter the 6-digit code."; render(); document.getElementById("otp")?.focus(); return; }
  state.ui.login = null; actions["sign-in"]();
}

export const actions = {
  "login-show": () => { const pw = document.getElementById("password")?.value || ""; state.ui.login.email = document.getElementById("email")?.value || ""; state.ui.login.show = !state.ui.login.show; render(); const el = document.getElementById("password"); el.value = pw; el.focus(); },
  "login-back": () => { state.ui.login = { step: "password", email: "", err: null, show: false }; render(); },
  "login-key": () => toast("Touch your security key", "Your browser will ask for it.", "shield-lock"),
  "login-forgot": () => toast("Reset link sent", "If the address is registered, an email is on its way.", "circle-check"),
  "sign-in": () => { state.ui.login = null; location.hash = "#/metrics"; },
  "dl-os": (el) => { state.ui.os = el.dataset.value; render(); },
  "dl-all": () => document.getElementById("all-downloads")?.scrollIntoView({ behavior: "smooth" }),
  download: (el) => toast("Download started", el.dataset.file, "download"),
  "open-app": () => toast("Opening KeyConnect", "keyconnect://open?server=https://keyconnect.example.com", "external-link"),
};
