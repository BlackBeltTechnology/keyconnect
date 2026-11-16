// Download page: signed-in users get the desktop app for their OS, then hand the session to the app.
import { html } from "../lib/html.js";
import { icon, button, panel, badge, steps, copyable, pageHead, segmented } from "../components/ui.js";
import { state, render, toast } from "../app.js";

const RELEASE = { version: "0.9.0", date: "Nov 12, 2026", server: "https://keys.northwind-labs.dev" };

const PLATFORMS = {
  mac: { name: "macOS", icon: "brand-apple", req: "macOS 12 or later, Apple silicon and Intel",
    files: [{ label: "Universal installer", file: `KeyConnect-${RELEASE.version}-universal.dmg`, size: "14.2 MB", primary: true }] },
  windows: { name: "Windows", icon: "brand-windows", req: "Windows 10 or 11",
    files: [{ label: "Installer (x64)", file: `KeyConnect-${RELEASE.version}-x64.msi`, size: "9.8 MB", primary: true },
            { label: "Installer (ARM64)", file: `KeyConnect-${RELEASE.version}-arm64.msi`, size: "9.6 MB" }] },
  linux: { name: "Linux", icon: "terminal-2", req: "x64 and ARM64, glibc 2.31 or later",
    files: [{ label: "AppImage (any distribution)", file: `KeyConnect-${RELEASE.version}-x86_64.AppImage`, size: "16.4 MB", primary: true },
            { label: "Debian / Ubuntu", file: `keyconnect_${RELEASE.version}_amd64.deb`, size: "10.1 MB" },
            { label: "Fedora / RHEL", file: `keyconnect-${RELEASE.version}.x86_64.rpm`, size: "10.3 MB" }] },
};

/** Best guess from the browser; the user can switch. */
export const detectOS = () => {
  const ua = (navigator.userAgentData?.platform || navigator.platform || navigator.userAgent || "").toLowerCase();
  return ua.includes("win") ? "windows" : ua.includes("linux") || ua.includes("x11") ? "linux" : "mac";
};

const fileRow = (f) => html`<li class="row-between" style="gap:var(--space-3)">
  <div class="stack" style="gap:2px;min-width:0"><span>${f.label}</span><span class="mono faint" style="font-size:var(--text-xs);overflow-wrap:anywhere">${f.file} · ${f.size}</span></div>
  ${button({ label: "Download", icon: "download", size: "sm", variant: f.primary ? "" : "ghost", action: "download", attrs: `data-file="${f.file}"` })}</li>`;

export function download() {
  const os = state.ui.os || detectOS();
  const p = PLATFORMS[os]; const main = p.files.find((f) => f.primary);
  return html`${pageHead({ title: "Get the desktop app", desc: "Connect your accounts, ask for a share and answer requests from a small app on your computer. It works for everyone in your group." })}
  <div class="stack">
    ${panel({ body: html`<div class="row wrap" style="gap:var(--space-6);padding-top:var(--space-4);align-items:center">
      <span class="provider-logo" style="width:48px;height:48px" aria-hidden="true">${icon(p.icon)}</span>
      <div class="grow stack" style="gap:var(--space-1)"><h2 style="font-size:var(--text-xl)">KeyConnect for ${p.name}</h2>
        <p class="muted">Version ${RELEASE.version} · ${p.req}</p></div>
      ${button({ label: `Download for ${p.name}`, icon: "download", variant: "primary", action: "download", attrs: `data-file="${main.file}"` })}</div>
      <div class="row wrap" style="margin-top:var(--space-4);gap:var(--space-3)"><span class="muted" style="font-size:var(--text-sm)">Not on ${p.name}?</span>
        ${segmented(Object.entries(PLATFORMS).map(([id, x]) => ({ id, label: x.name })), os, "dl-os", "Operating system")}</div>` })}
    <div class="grid grid-3">
      ${Object.entries(PLATFORMS).map(([id, x]) => panel({ title: x.name, icon: x.icon, sub: x.req, actions: id === os ? badge("Your system", "outline") : "",
        body: html`<ul class="list" style="padding:0">${x.files.map(fileRow)}</ul>` }))}
    </div>
    <div class="grid grid-2">
      ${panel({ title: "After installing", body: html`<div class="stack">
        ${steps(["Open KeyConnect", "Click Open in app below, or sign in with the server address", "Connect an account or ask someone in your group for a share"], -1)}
        <div class="row wrap">${button({ label: "Open in app", icon: "external-link", variant: "primary", action: "open-app" })}<span class="muted" style="font-size:var(--text-sm)">Signs the app in as you. No password needed.</span></div>
        <div class="stack" style="gap:var(--space-1)"><span class="label">Server address</span>${copyable(RELEASE.server)}</div></div>` })}
      ${panel({ title: "Release", body: html`<div class="stack" style="font-size:var(--text-sm)">
        <p>Version ${RELEASE.version}, released ${RELEASE.date}. The app updates itself when a new version is out.</p>
        <p class="muted">Installers are signed (macOS notarized, Windows Authenticode). Check a download against its SHA-256 checksum if you like.</p>
        <div class="row wrap">${button({ label: "Release notes", icon: "file-text", size: "sm", variant: "ghost" })}${button({ label: "Checksums", icon: "shield-check", size: "sm", variant: "ghost" })}</div></div>` })}
    </div>
  </div>`;
}

export const actions = {
  "dl-os": (el) => { state.ui.os = el.dataset.value; render(); },
  download: (el) => toast("Download started", el.dataset.file, "download"),
  "open-app": () => toast("Opening KeyConnect", "If nothing happens, install the app first, then try again.", "external-link"),
};
