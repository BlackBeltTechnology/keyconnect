// The front page: sign-in when signed out; the same page offers the desktop app download when signed in.
// Installers are identical for every server: no domain or group is baked in; the app gets both from the API
// through a one-time "Open in app" code.
import { html } from "../lib/html.js";
import { icon, button, segmented, field, input } from "../components/ui.js";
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


/* ---------------- brand panel backgrounds (mockup offers several; pick one) ---------------- */
export const BACKGROUNDS = [["none", "Plain"], ["dots", "Dot grid"], ["bars", "Quota bars"], ["network", "Accounts to one endpoint"], ["gauges", "Window gauges"], ["contours", "Contour lines"]];
const rnd = (seed) => () => ((seed = (seed * 16807) % 2147483647) / 2147483647);

function bgArt(kind) {
  if (kind === "none") return "";
  if (kind === "dots") return html`<div class="lg-bg lg-bg-dots" aria-hidden="true"></div>`;
  if (kind === "bars") {
    const r = rnd(7); const rows = Array.from({ length: 14 }, (_, i) => {
      const y = 40 + i * 44; const o = 20 + r() * 260, g = 30 + r() * 120, p = 20 + r() * 90; const x = 760 - (o + g + p) - r() * 140;
      const d = (r() * -9).toFixed(2), t = (7 + r() * 5).toFixed(1);
      return html`<g transform="translate(${x.toFixed(0)} ${y})"><g class="kc-bar" style="animation-duration:${t}s;animation-delay:${d}s"><rect width="${o.toFixed(0)}" height="10" rx="5" style="fill:var(--quota-owner)"/><rect x="${(o + 4).toFixed(0)}" width="${g.toFixed(0)}" height="10" rx="5" style="fill:var(--quota-grant)"/><rect x="${(o + g + 8).toFixed(0)}" width="${p.toFixed(0)}" height="10" rx="5" style="fill:var(--quota-public)"/></g></g>`;
    });
    return html`<svg class="lg-bg lg-bg-fade-left" viewBox="0 0 800 680" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">${rows}</svg>`;
  }
  if (kind === "network") {
    const cx = 600, cy = 340; const r = rnd(3);
    const nodes = Array.from({ length: 18 }, (_, i) => { const a = (i / 18) * Math.PI * 2 + r() * 0.3; const d = 170 + r() * 190; return [cx + Math.cos(a) * d, cy + Math.sin(a) * d * 0.85, i % 3]; });
    const col = ["var(--quota-owner)", "var(--quota-grant)", "var(--quota-public)"];
    return html`<svg class="lg-bg lg-bg-fade-left" viewBox="0 0 800 680" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
      ${nodes.map(([x, y]) => { const d = `M${x.toFixed(0)} ${y.toFixed(0)} Q ${((x + cx) / 2 + 30).toFixed(0)} ${((y + cy) / 2 - 30).toFixed(0)} ${cx} ${cy}`;
        return html`<path d="${d}" style="stroke:var(--border-strong);fill:none" stroke-width="1"/><path class="kc-flow" d="${d}" pathLength="100" style="stroke:var(--accent);fill:none;animation-delay:${(r() * -4).toFixed(2)}s" stroke-width="1.5"/>`; })}
      ${nodes.map(([x, y, k]) => html`<circle class="kc-node" cx="${x.toFixed(0)}" cy="${y.toFixed(0)}" r="${k === 0 ? 7 : 5}" style="fill:${col[k]};animation-delay:${(r() * -3).toFixed(2)}s"/>`)}
      <circle class="kc-pulse" cx="${cx}" cy="${cy}" r="34" style="fill:none;stroke:var(--accent)" stroke-width="2"/>
      <circle cx="${cx}" cy="${cy}" r="34" style="fill:var(--surface);stroke:var(--accent)" stroke-width="2"/><circle cx="${cx}" cy="${cy}" r="10" style="fill:var(--accent)"/></svg>`;
  }
  if (kind === "gauges") {
    const arc = (r, pct, color, w) => { const c = 2 * Math.PI * r; return html`<g class="kc-spin" style="animation-duration:${(40 + r / 4).toFixed(0)}s;animation-direction:${r % 100 ? "reverse" : "normal"}"><circle cx="620" cy="340" r="${r}" fill="none" stroke-width="${w}" stroke-linecap="round" style="stroke:${color}" stroke-dasharray="${(c * pct).toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 620 340)"/></g>`; };
    return html`<svg class="lg-bg lg-bg-fade-left" viewBox="0 0 800 680" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
      ${[90, 140, 190, 240, 290].map((r) => html`<circle cx="620" cy="340" r="${r}" fill="none" stroke-width="10" style="stroke:var(--surface-3)"/>`)}
      ${arc(90, 0.46, "var(--quota-owner)", 10)}${arc(140, 0.62, "var(--quota-grant)", 10)}${arc(190, 0.33, "var(--quota-public)", 10)}${arc(240, 0.71, "var(--quota-owner)", 10)}${arc(290, 0.18, "var(--quota-grant)", 10)}</svg>`;
  }
  if (kind === "contours") {
    const lines = Array.from({ length: 16 }, (_, i) => { const k = i * 26; return html`<path class="kc-wave" d="M ${-250} ${120 + k} C 0 ${40 + k * 1.1}, 220 ${260 + k * 0.8}, 420 ${150 + k} S 700 ${90 + k * 1.2}, 900 ${180 + k} S 1100 ${120 + k}, 1250 ${160 + k}" fill="none" stroke-width="1" style="stroke:${i % 5 === 0 ? "var(--accent)" : "var(--border-strong)"};animation-delay:${(i * -0.7).toFixed(1)}s"/>`; });
    return html`<svg class="lg-bg lg-bg-fade-left" viewBox="0 0 800 680" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">${lines}</svg>`;
  }
  return "";
}

/* ---------------- login: the only public page ---------------- */
export const login = () => html`<div class="lg">
  <section class="lg-brand" aria-labelledby="lg-h" data-bg="${state.bg}">
    ${bgArt(state.bg)}
    <a class="brand" href="#/"><span class="brand-mark">${icon("key", "icon-sm")}</span>KeyConnect</a>
    <div class="lg-copy">
      <h1 id="lg-h">One team. Every AI subscription.</h1>
      <p>Pool the Claude, ChatGPT and Copilot plans your team already pays for. Owners decide how much to share, everyone else asks, and every tool connects through one endpoint.</p>
    </div>
    <figure class="lg-shot" aria-hidden="true"><img class="only-dark" src="assets/app-dark.png" width="400" height="680" alt=""><img class="only-light" src="assets/app-light.png" width="400" height="680" alt=""></figure>
  </section>
  <main id="main" class="lg-form">
    <div class="lg-tools">${button({ icon: state.theme === "light" ? "moon" : "sun", variant: "ghost", title: { dark: "Switch to light theme", light: "Switch to high contrast theme", contrast: "Switch to dark theme" }[state.theme] || "Switch theme", action: "cycle-theme" })}</div>
    ${state.signedIn ? downloadCard() : signInCard()}
    <p class="lg-foot faint">KeyConnect 0.9.0 · Self-hosted</p>
    <div class="mock-panel" aria-label="Mockup controls (not part of the product)"><strong class="faint">Mockup</strong>
      <label class="sr-only" for="demo-bg">Background</label><select id="demo-bg" class="select" data-change="bg">${BACKGROUNDS.map(([id, label]) => html`<option value="${id}" ${state.bg === id ? "selected" : ""}>${label}</option>`)}</select></div>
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
    <div class="lg-or" role="separator"><span>or</span></div>
    <div class="stack" style="gap:var(--space-2)">
      ${button({ label: "Continue with GitHub", icon: "brand-github", action: "sign-in", attrs: 'style="width:100%"' })}
      ${button({ label: "Continue with single sign-on", icon: "shield-lock", action: "sign-in", attrs: 'style="width:100%"' })}
    </div>
    <p class="lg-note">${icon("lock", "icon-sm")}<span>Secured by Keycloak. No account? Ask your KeyConnect admin to add you to a group.</span></p>
  </form>`;
}

/** Same page once signed in: the sign-in card becomes the desktop app download. */
function downloadCard() {
  const os = state.ui.os || detectOS(); const p = PLATFORMS[os];
  return html`<div class="lg-card stack-lg">
    <div class="row-between" style="gap:var(--space-3)"><span class="lg-user">${icon("circle-check", "icon-sm")}<span>${me.name} · ${me.group}</span></span>${button({ icon: "logout", size: "sm", variant: "ghost", title: "Sign out", action: "sign-out" })}</div>
    <div class="stack" style="gap:var(--space-2)"><h2>Get the desktop app</h2><p class="muted">Connect your accounts, ask for a share and answer requests.</p></div>
    ${segmented(Object.entries(PLATFORMS).map(([id, x]) => ({ id, label: x.name })), os, "dl-os", "Operating system")}
    ${button({ label: `Download for ${p.name}`, icon: "download", variant: "primary", action: "download", attrs: `data-file="${p.files[0][1]}" style="height:44px;width:100%"` })}
    <p class="faint" style="font-size:var(--text-xs);margin-top:calc(-1 * var(--space-3))">Version ${VERSION} · ${p.req}${p.files.length > 1 ? html` · also ${p.files.slice(1).map(([label, file], i) => html`${i ? ", " : ""}<button type="button" class="lp-linkbtn" style="font-size:inherit;text-decoration:underline" data-action="download" data-file="${file}">${label}</button>`)}` : ""}</p>
    <div class="stack" style="gap:var(--space-2)">${button({ label: "Open in app", icon: "external-link", action: "open-app", attrs: 'style="width:100%"' })}
      <p class="faint" style="font-size:var(--text-xs)">Already installed? This signs the app in as you with a one-time code.</p></div>
    <a class="lg-link" href="#/metrics">${icon("chart-line", "icon-sm")}Usage metrics for you and ${me.group}${icon("arrow-right", "icon-sm")}</a>
  </div>`;
}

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
  "sign-in": () => { state.signedIn = true; state.ui.login = null; localStorage.setItem("kc-signed-in", "1"); render(); },
  "dl-os": (el) => { state.ui.os = el.dataset.value; render(); },
  download: (el) => toast("Download started", el.dataset.file, "download"),
  "open-app": () => toast("Opening KeyConnect", "One-time code sent to the app. It expires in 60 seconds.", "external-link"),
};
