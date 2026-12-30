// Desktop app page (ported from the `download` view in mockups/web/js/views/welcome.js): download, install, sign in.
// Installers are identical for every server and come from /api/web/downloads with short-lived signed URLs; the file name
// ends in this server's address, which the app offers on its first start (easy-first-sign-in). "Open in app" passes the server
// address and a short code of who is signed in here (`whoCode`: no name, email or id), so the app can say that it is open for
// somebody else; the app confirms the host, then signs in with Keycloak itself.
import { html } from "../lib/html.js";
import { icon, button, segmented, panel, foldPanel, pageHead, table, copyable, kv, asksNote, alert, skeletonPanels, errorState } from "../components/ui.js";
import { api } from "../api/client.js";
import { state, render } from "../app.js";
import { serverOf } from "./api.js";

const OS = {
  macos: { name: "macOS", req: "macOS 12 or newer.", install: "Open the file and drag KeyConnect to Applications." },
  windows: { name: "Windows", req: "Windows 10 or 11. A portable .zip is under All downloads.", install: "Open the file and follow the installer." },
  linux: { name: "Linux", req: "The .deb is for Debian and Ubuntu. The AppImage runs on any Linux.", install: "AppImage: right-click the file, choose Properties, allow it to run as a program, then open it. .deb: open the file and click Install." },
};
const ARCH = { x64: "x64", arm64: "ARM64" };
const MAC = { arm64: "Apple silicon", x64: "Intel" };
const label = (i) => (i.format === "dmg" ? `${MAC[i.arch]} .dmg` : i.format === "exe" ? `Installer ${ARCH[i.arch]}` : i.format === "zip" ? `Portable .zip ${ARCH[i.arch]}`
  : i.format === "AppImage" ? `AppImage ${ARCH[i.arch]}` : `.${i.format} ${ARCH[i.arch]}`);
const autoUpdates = (i) => i.format !== "deb";
const updateNote = (i) => (autoUpdates(i) ? "Updates itself" : "Download new versions from this page");
const size = (b) => `${(b / 1e6).toFixed(1)} MB`;
const serverLabel = (f) => (f.kind === "bundle" ? "Server bundle" : `Offline images ${f.arch}`);

// The lower panels start closed; what the visitor opened stays open when the page is drawn again (another system chosen).
const isOpen = (id, first = false) => state.ui.dlOpen?.[id] ?? first;
document.addEventListener("click", (e) => { const d = e.target.closest?.(".panel-fold > summary")?.parentElement; if (d) state.ui.dlOpen = { ...state.ui.dlOpen, [d.id]: !d.open }; });

/** Server release artifacts: the bundle and the offline image sets (absent when the release has none). */
const serverPanel = (files) => {
  if (!files?.length) return "";
  return foldPanel({ id: "server-downloads", open: isOpen("server-downloads"), title: "Server", sub: "Run your own KeyConnect server: Docker Compose on Linux, amd64 or arm64.", icon: "server", flush: true, body: table({ caption: "Server downloads", columns: [
    { label: "Package", render: serverLabel }, { label: "File", render: (f) => html`<code>${f.file_name}</code>` },
    { label: "Size", align: "right", value: (f) => f.size_bytes, render: (f) => (f.size_bytes == null ? html`<span class="faint">Large</span>` : html`<span title="${f.size_bytes} bytes">${size(f.size_bytes)}</span>`) },
    { label: "", align: "right", render: (f) => dl(f, { size: "sm" }) },
  ], rows: files }) });
};
/** What a system installs from, and its processor when the browser doesn't say (Apple silicon, else x64). */
const DEFAULT = { macos: ["dmg", "arm64"], windows: ["exe", "x64"], linux: ["AppImage", "x64"] };
/** Firefox of Debian and Ubuntu says so; Chrome never does. */
const debian = () => /ubuntu|debian/i.test(navigator.userAgent);
/** The offered installer: the system's format (or `format`) for this processor, else its usual one, else any file for it. */
export const pickInstaller = (files, os, arch, format = DEFAULT[os]?.[0]) => {
  const usual = DEFAULT[os]?.[1], of = (a) => files.find((i) => i.os === os && i.format === format && i.arch === a);
  return of(arch) ?? of(usual) ?? files.find((i) => i.os === os);
};

/** macos | windows | linux, or null on phones, tablets and ChromeOS (no installer for them). */
export const detectOS = (ua = navigator.userAgent) => {
  const s = ua.toLowerCase();
  if (/android|iphone|ipad|ipod|cros/.test(s)) return null;
  if (s.includes("windows")) return "windows";
  if (s.includes("mac os") || s.includes("macintosh")) return "macos";
  if (s.includes("linux") || s.includes("x11")) return "linux";
  return null;
};

/** arm64 | x64, or null when the browser doesn't say (Safari and Firefox on a Mac): then each system's usual one. */
export const detectArch = async (nav = navigator) => {
  const { architecture } = (await nav.userAgentData?.getHighEntropyValues(["architecture"]).catch(() => null)) ?? {};
  return architecture === "arm" || /aarch64|arm64/i.test(nav.userAgent) ? "arm64" : architecture === "x86" ? "x64" : null;
};

/** Who is signed in here, for the app to compare with its own account (deeplink.rs `who_code`): the first 12 hex digits of
 * SHA-256 over server and random user id. It names nobody and differs per server. Null without https (no crypto.subtle). */
export const whoCode = async (server, userId) => {
  if (!globalThis.crypto?.subtle) return null;
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`${server}|${userId}`));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 12);
};

export const load = async () => {
  const [downloads, access, arch, me] = await Promise.all([api.downloads(), api.access(), detectArch(), state.me ?? api.me()]);
  return { downloads, access, arch, who: await whoCode(serverOf(access), me.user_id) };
};

/** `/download?welcome`: a new person who just joined through an invite link (join.js). */
const welcome = (group) => (group && new URLSearchParams(location.search).has("welcome")
  ? alert({ tone: "ok", body: `You're in ${group}. Next: ${detectOS() ? "get the desktop app." : "open this page on your computer to get the desktop app."}` }) : "");

const dl = (i, opts = {}) => html`<a class="${["btn", opts.variant && `btn-${opts.variant}`, opts.size && `btn-${opts.size}`, opts.cls].filter(Boolean).join(" ")}" href="${i.url}" download="${i.file_name}">${icon("download", opts.size === "sm" ? "icon-sm" : "")}<span>${opts.label || "Download"}</span></a>`;

const step = (n, title, body) => html`<li class="stack gap-2"><h3 class="label">${n}. ${title}</h3>${body}</li>`;

export const view = ({ page }) => {
  const me = state.me;
  const h = pageHead({ title: "Desktop app", desc: "Your accounts, share requests and expiring sign-ins, in the menu bar or tray." });
  if (page.status === "loading") return html`${h}${skeletonPanels(2)}`;
  if (page.status === "error") return html`${h}${panel({ body: errorState({}) })}`;
  const { downloads: d, access, arch, who } = page.data;
  const server = serverOf(access);
  const os = state.ui.os === undefined ? detectOS() : state.ui.os;
  const p = os && OS[os];
  const files = d.installers.filter((i) => i.os === os);
  const main = pickInstaller(files, os, arch, os === "linux" && debian() ? "deb" : undefined);
  const second = main && os === "linux" ? files.find((i) => i.format !== main.format && i.arch === main.arch) : null;
  const alt = main && os !== "linux" ? files.find((i) => i.format === main.format && i.arch !== main.arch) : null;
  const other = alt && { macos: { arm64: ["On an Apple silicon Mac?", "Apple silicon .dmg"], x64: ["On an Intel Mac?", "Intel .dmg"] }, windows: { arm64: ["On an ARM64 PC?", "ARM64 installer"], x64: ["On an x64 PC?", "x64 installer"] } }[os][alt.arch];
  const updates = os === "linux" ? "AppImage: Automatic, from this server. .deb: Download new versions from this page."
    : os ? "Automatic, from this server" : "macOS, Windows and AppImage: Automatic, from this server. .deb: Download new versions from this page.";
  const openInApp = detectOS() ? button({ label: "Open in app", icon: "external-link", href: `keyconnect://open?server=${server}${who ? `&who=${who}` : ""}` }) : ""; // no app on a phone
  return html`${h}
  <div class="stack-lg">${welcome(me.group?.name)}${asksNote(me.open_asks)}<div class="grid grid-2">
    ${panel({ title: "Get the desktop app", sub: `Version ${d.version}`, icon: "download", body: html`<div class="stack-lg">
      ${segmented(Object.entries(OS).map(([id, x]) => ({ id, label: x.name })), os, "dl-os", "Operating system")}
      ${main ? html`<ol class="stack-lg path">
      ${step(1, "Download", html`${dl(main, { label: `Download for ${p.name}`, variant: "primary", cls: "btn-tall" })}
      ${second ? dl(second, { label: `Download the ${second.format === "deb" ? ".deb (Debian, Ubuntu)" : "AppImage"}` }) : ""}
      <p class="faint text-xs">${label(main)}. ${p.req}</p>
      ${alt ? html`<p class="text-sm">${other[0]} <a href="${alt.url}" download="${alt.file_name}">Download the ${other[1]}</a></p>` : ""}
      ${os === "linux" ? html`<p class="text-sm">Another processor? <a href="#all-downloads" data-action="dl-all">See all Linux downloads</a></p>` : ""}`)}
      ${step(2, "Install", html`<p class="muted text-sm">${p.install}</p>`)}
      ${step(3, "Open and sign in", html`<p class="muted text-sm">The app shows this server. Click <b>Sign in</b>.</p>
      ${openInApp ? html`${openInApp}<p class="faint text-xs">Already installed, or the app asks for an address? Use Open in app.</p>` : ""}`)}</ol>`
      : html`<p class="muted text-sm">Choose your system above, or pick a file from All downloads.</p>${openInApp}`}</div>` })}
    ${panel({ title: "Connect to this server", sub: "Only needed if the app asks for the address", icon: "plug", body: html`<div class="stack-lg">
      ${kv([["Server", server.replace(/^https:\/\//, "")], ["Signed in as", `${me.name} · ${me.group?.name || "no group"}`], ["Updates", updates]])}
      ${copyable(server, "Copy server address")}</div>` })}
  </div>
  ${os ? "" : alert({ tone: "info", title: "The desktop app is not available for this device", body: "It runs on macOS, Windows and Linux. Every installer is listed below." })}
  ${foldPanel({ id: "all-downloads", open: isOpen("all-downloads", !os), icon: "file-text", title: "All downloads", sub: "Every installer for macOS, Windows and Linux.", flush: true, body: table({ caption: "All installers", columns: [
    { label: "System", filter: "choice", value: (i) => OS[i.os].name, render: (i) => OS[i.os].name }, { label: "Package", render: label }, { label: "File", render: (i) => html`<code>${i.file_name}</code>` },
    { label: "Size", align: "right", value: (i) => i.size_bytes, render: (i) => html`<span title="${i.size_bytes} bytes">${size(i.size_bytes)}</span>` }, { label: "Updates", render: updateNote },
    { label: "", align: "right", render: (i) => dl(i, { size: "sm" }) },
  ], rows: d.installers }) })}
  ${serverPanel(d.server)}</div>`;
};

export const actions = {
  "dl-os": (el) => { state.ui.os = el.dataset.value; render(); },
  "dl-all": () => { const all = document.getElementById("all-downloads"); all.open = true; state.ui.dlOpen = { ...state.ui.dlOpen, "all-downloads": true }; all.scrollIntoView({ block: "start" }); },
};
