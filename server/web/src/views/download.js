// Desktop app page (ported from the `download` view in mockups/web/js/views/welcome.js). Installers are identical for
// every server and come from /api/web/downloads with short-lived signed URLs. "Open in app" passes only the server
// address (keyconnect://open?server=...); the app confirms the host, then signs in with Keycloak itself.
import { html } from "../lib/html.js";
import { icon, button, segmented, panel, pageHead, table, copyable, kv, asksNote, alert, skeletonPanels, errorState } from "../components/ui.js";
import { api } from "../api/client.js";
import { state, render } from "../app.js";
import { serverOf } from "./api.js";

const OS = {
  macos: { name: "macOS", req: "macOS 12+, Apple silicon. Intel is linked below." },
  windows: { name: "Windows", req: "Windows 10 or 11, x64. ARM64 is linked below; a portable .zip is under All downloads." },
  linux: { name: "Linux", req: "AppImage for x64. Other formats and ARM64 are listed below." },
};
const ARCH = { x64: "x64", arm64: "ARM64" };
const MAC = { arm64: "Apple silicon", x64: "Intel" };
const label = (i) => (i.format === "dmg" ? `${MAC[i.arch]} .dmg` : i.format === "exe" ? `Installer ${ARCH[i.arch]}` : i.format === "zip" ? `Portable .zip ${ARCH[i.arch]}`
  : i.format === "AppImage" ? `AppImage ${ARCH[i.arch]}` : `.${i.format} ${ARCH[i.arch]}`);
const autoUpdates = (i) => i.format !== "deb";
const updateNote = (i) => (autoUpdates(i) ? "Updates itself" : "Download new versions from this page");
const size = (b) => `${(b / 1e6).toFixed(1)} MB`;
const serverLabel = (f) => (f.kind === "bundle" ? "Server bundle (compose files, config templates, install.sh)" : `Offline images ${f.arch}`);

/** Server release artifacts: the bundle and the offline image sets (absent when the release has none). */
const serverPanel = (files) => {
  if (!files?.length) return "";
  const bundle = files.find((f) => f.kind === "bundle");
  const images = files.find((f) => f.kind === "images");
  return panel({ id: "server-downloads", title: "Server", sub: "Run your own KeyConnect server: Docker Compose on Linux, amd64 or arm64.", icon: "server", flush: true, body: html`${table({ caption: "Server downloads", columns: [
    { label: "Package", render: serverLabel }, { label: "File", render: (f) => html`<code>${f.file_name}</code>` },
    { label: "Size", align: "right", render: (f) => (f.size_bytes == null ? html`<span class="faint">Large</span>` : html`<span title="${f.size_bytes} bytes">${size(f.size_bytes)}</span>`) },
    { label: "", align: "right", render: (f) => dl(f, { size: "sm" }) },
  ], rows: files })}
    <div class="stack gap-2 pad">${bundle ? copyable(bundle.install, "Copy install command") : ""}
      ${images ? html`<p class="faint text-sm">${images.install}. See docs/deploy.md in the bundle.</p>` : ""}</div>` });
};
/** The OS default: macOS Apple silicon .dmg, Windows x64 installer, Linux x86_64 AppImage (whatever the CPU). */
const DEFAULT = { macos: (i) => i.format === "dmg" && i.arch === "arm64", windows: (i) => i.format === "exe" && i.arch === "x64", linux: (i) => i.format === "AppImage" && i.arch === "x64" };

/** macos | windows | linux, or null on phones, tablets and ChromeOS (no installer for them). */
export const detectOS = (ua = navigator.userAgent) => {
  const s = ua.toLowerCase();
  if (/android|iphone|ipad|ipod|cros/.test(s)) return null;
  if (s.includes("windows")) return "windows";
  if (s.includes("mac os") || s.includes("macintosh")) return "macos";
  if (s.includes("linux") || s.includes("x11")) return "linux";
  return null;
};

/** Linux verification lines: detached GPG signatures for .deb and AppImage (only files that have one). */
export const verifyCommands = (installers) => installers.filter((i) => i.os === "linux" && i.signature_url)
  .map((i) => `gpg --verify ${i.file_name}.asc ${i.file_name}`);

// coreutils on Linux (shasum needs perl, absent on minimal systems); shasum ships with macOS
export const SUMS_CHECKS = ["sha256sum -c --ignore-missing SHA256SUMS", "shasum -a 256 -c --ignore-missing SHA256SUMS"];

// Claims only what this release has: GPG parts only with a fingerprint (an unsigned release has none; v0.1.1).
const verifyPanel = (d) => {
  const gpg = Boolean(d.gpg_fingerprint);
  const sums = html`<a href="${d.sha256sums_url || `/updates/${d.version}/SHA256SUMS`}">${icon("file-text", "icon-sm")} SHA256SUMS</a>`;
  const body = gpg
    ? html`<div class="stack-lg"><div class="row wrap gap-4 text-sm">${sums}
        <a href="${d.gpg_public_key_url}">${icon("key", "icon-sm")} Public key</a></div>
      ${kv([["GPG key fingerprint", html`<code>${d.gpg_fingerprint}</code>`]])}
      <div class="stack gap-2"><span class="faint text-sm">In the download folder, after importing the public key:</span>
        ${verifyCommands(d.installers).map((c) => copyable(c, "Copy verify command"))}</div></div>`
    : html`<div class="stack-lg"><div class="row wrap gap-4 text-sm">${sums}</div>
      <div class="stack gap-2"><span class="faint text-sm">In the download folder, next to SHA256SUMS (Linux, then macOS):</span>
        ${SUMS_CHECKS.map((c) => copyable(c, "Copy check command"))}</div></div>`;
  const sub = gpg ? "Optional. Linux files carry GPG signatures; every file is listed in SHA256SUMS."
    : "Optional. Every file is listed in SHA256SUMS.";
  return panel({ title: "Verify your download", sub, icon: "shield-check", body });
};

export const load = async () => {
  const [downloads, access] = await Promise.all([api.downloads(), api.access()]);
  return { downloads, access };
};

const dl = (i, opts = {}) => html`<a class="${["btn", opts.variant && `btn-${opts.variant}`, opts.size && `btn-${opts.size}`, opts.cls].filter(Boolean).join(" ")}" href="${i.url}" download="${i.file_name}">${icon("download", opts.size === "sm" ? "icon-sm" : "")}<span>${opts.label || "Download"}</span></a>`;

export const view = ({ page }) => {
  const me = state.me;
  const h = pageHead({ title: "Desktop app", desc: "Runs quietly in the background: notifies you about share requests and expiring logins, with quick actions for your accounts and requests. Tools connect through API access, not the app." });
  if (page.status === "loading") return html`${h}${skeletonPanels(2)}`;
  if (page.status === "error") return html`${h}${panel({ body: errorState({}) })}`;
  const { downloads: d, access } = page.data;
  const server = serverOf(access);
  const os = state.ui.os === undefined ? detectOS() : state.ui.os;
  const p = os && OS[os];
  const files = d.installers.filter((i) => i.os === os);
  const main = files.find(DEFAULT[os] || (() => false));
  const alt = os === "windows" ? files.find((i) => i.arch === "arm64" && i.format === "exe") : os === "macos" ? files.find((i) => i.arch === "x64") : null;
  const updates = os === "linux" ? "AppImage: Automatic, from this server. .deb: Download new versions from this page."
    : os ? "Automatic, from this server" : "macOS, Windows and AppImage: Automatic, from this server. .deb: Download new versions from this page.";
  return html`${h}
  <div class="stack-lg">${asksNote(me.open_asks)}<div class="grid grid-2">
    ${panel({ title: "Get the desktop app", sub: `Version ${d.version}`, icon: "download", body: html`<div class="stack-lg">
      ${segmented(Object.entries(OS).map(([id, x]) => ({ id, label: x.name })), os, "dl-os", "Operating system")}
      ${main ? html`${dl(main, { label: `Download for ${p.name}`, variant: "primary", cls: "btn-tall" })}
      <p class="faint text-xs pull-up">${p.req}</p>` : html`<p class="muted text-sm">Choose your system above, or pick a file from All downloads.</p>`}
      ${alt ? html`<p class="text-sm">${os === "macos" ? "On an Intel Mac?" : "On an ARM64 PC?"} <a href="${alt.url}" download="${alt.file_name}">Download the ${os === "macos" ? "Intel .dmg" : "ARM64 installer"}</a></p>` : ""}
      ${os === "linux" ? html`<p class="text-sm">Need .deb or ARM64? <a href="#all-downloads">See all Linux downloads</a></p>` : ""}
      <div class="stack gap-2">${button({ label: "Open in app", icon: "external-link", href: `keyconnect://open?server=${server}` })}
        <p class="faint text-xs">Already installed? This opens the app with this server's address. Confirm it there and sign in.</p></div></div>` })}
    ${panel({ title: "Connect to this server", sub: "Only needed if you don't use Open in app", icon: "plug", body: html`<div class="stack-lg">
      ${kv([["Server", server.replace(/^https:\/\//, "")], ["Signed in as", `${me.name} · ${me.group?.name || "no group"}`], ["Updates", updates]])}
      ${copyable(server, "Copy server address")}</div>` })}
  </div>
  ${os ? "" : alert({ tone: "info", title: "The desktop app is not available for this device", body: "It runs on macOS, Windows and Linux. Every installer is listed below." })}
  ${panel({ id: "all-downloads", title: "All downloads", sub: "The same installers work for every team.", flush: true, body: table({ caption: "All installers", columns: [
    { label: "System", render: (i) => OS[i.os].name }, { label: "Package", render: label }, { label: "File", render: (i) => html`<code>${i.file_name}</code>` },
    { label: "Size", align: "right", render: (i) => html`<span title="${i.size_bytes} bytes">${size(i.size_bytes)}</span>` }, { label: "Updates", render: updateNote },
    { label: "", align: "right", render: (i) => dl(i, { size: "sm" }) },
  ], rows: d.installers }) })}
  ${serverPanel(d.server)}
  ${verifyPanel(d)}</div>`;
};

export const actions = {
  "dl-os": (el) => { state.ui.os = el.dataset.value; render(); },
};
