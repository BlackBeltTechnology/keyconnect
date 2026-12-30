// L1: API access and Desktop app pages (spec web-frontend).
import { afterEach, expect, test, vi } from "vitest";
import { detectArch, detectOS, pickInstaller } from "../views/download.js";
import { DOWNLOADS } from "../api/mock.js";
import { open, text, click, byText } from "./harness";

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });
const stubClipboard = (writeText: (t: string) => Promise<void>) => Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });

test("E411 Copy base URL copies https://<domain>/v1 and only that button says Copied (no re-render)", async () => {
  const writeText = vi.fn((_t: string) => Promise.resolve());
  stubClipboard(writeText);
  await open("/api-access", { access: { base_url: "https://kc.test.example/v1", key_prefix: "sk-kc-", chat_completions_families: [] } });
  const btn = document.querySelector('[title="Copy base URL"]') as HTMLButtonElement;
  const main = document.querySelector("#app")!.firstElementChild;
  const snippet = byText("button", /^Copy/) as HTMLButtonElement; // the tool snippet's labelled copy button
  btn.focus();
  await click(btn);
  expect(writeText).toHaveBeenCalledWith("https://kc.test.example/v1");
  expect(document.querySelector("#app")!.firstElementChild).toBe(main); // same DOM nodes: nothing re-rendered
  expect(document.querySelector('[title="Copied"]')).toBe(btn);
  expect(btn.hasAttribute("data-copied")).toBe(true);
  expect(btn.getAttribute("aria-label")).toBe("Copied");
  expect(document.activeElement).toBe(btn); // focus kept
  expect(snippet.hasAttribute("data-copied")).toBe(false); // the other copy buttons are untouched
  expect(document.querySelectorAll("[data-copied]").length).toBe(1);
  expect(document.querySelector(".toast")).toBeNull(); // no toast (a toast used to re-render the whole page)
  expect(text()).toContain("GET /v1/models");
  await new Promise((r) => setTimeout(r, 1600));
  expect(btn.hasAttribute("data-copied")).toBe(false);
  expect(btn.getAttribute("aria-label")).toBe("Copy base URL");
  expect(document.querySelector("#app")!.firstElementChild).toBe(main);
});

test("copy: tool snippet, the new key in its dialog and the Desktop app page copy in place", async () => {
  const writeText = vi.fn((_t: string) => Promise.resolve());
  stubClipboard(writeText);
  await open("/api-access");
  const main = document.querySelector("#app")!.firstElementChild;
  const snippet = byText("button", /^Copy/) as HTMLButtonElement;
  await click(snippet);
  expect(writeText).toHaveBeenLastCalledWith("pi install npm:@blackbelt-technology/pi-keyconnect");
  expect(snippet.hasAttribute("data-copied")).toBe(true);
  expect(snippet.getAttribute("aria-label")).toBe("Copied");
  expect(document.querySelector("#app")!.firstElementChild).toBe(main);

  await click(byText("button", "New key"));
  (document.getElementById("key-name") as HTMLInputElement).value = "tablet";
  document.getElementById("new-key-form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  await new Promise((r) => setTimeout(r, 10));
  const modal = document.querySelector(".modal");
  const keyBtn = document.querySelector('[title="Copy key"]') as HTMLButtonElement;
  keyBtn.focus();
  await click(keyBtn);
  expect(writeText).toHaveBeenLastCalledWith("sk-kc-N3w9xTqL2vR8mZ4pB7cY1dF6");
  expect(document.querySelector(".modal")).toBe(modal);
  expect(document.activeElement).toBe(keyBtn);
  expect(keyBtn.hasAttribute("data-copied")).toBe(true);

  await open("/download");
  const page = document.querySelector("#app")!.firstElementChild;
  const server = document.querySelector('[title="Copy server address"]') as HTMLButtonElement;
  await click(server);
  expect(server.hasAttribute("data-copied")).toBe(true);
  expect(document.querySelectorAll("[data-copied]").length).toBe(1);
  expect(document.querySelector("#app")!.firstElementChild).toBe(page);
});

test("copy: a refused clipboard says so and does not claim Copied", async () => {
  stubClipboard(() => Promise.reject(new Error("denied")));
  await open("/api-access");
  const btn = document.querySelector('[title="Copy base URL"]') as HTMLButtonElement;
  await click(btn);
  expect(btn.hasAttribute("data-copied")).toBe(false);
  expect(text()).toContain("Could not copy");
});

test("E412 families failing openai-responses are listed for chat completions and excluded from the recommendation", async () => {
  await open("/api-access", { access: { base_url: "https://kc.test.example/v1", key_prefix: "sk-kc-", chat_completions_families: ["Kimi"] } });
  expect(text()).toContain("Use chat completions for Kimi.");
  expect(text()).toContain("for every model except Kimi.");
  await open("/api-access");
  expect(text()).not.toMatch(/chat completions for/);
  expect(text()).not.toContain("except");
});

test("E413 new key: full key shown once in the dialog, the list shows only prefixes afterwards", async () => {
  const mock = await open("/api-access");
  await click(byText("button", "New key"));
  (document.getElementById("key-name") as HTMLInputElement).value = "build-server";
  document.getElementById("new-key-form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  await new Promise((r) => setTimeout(r, 10));
  const dialog = document.querySelector(".modal")!.textContent!;
  expect(dialog).toContain("Key created");
  expect(dialog).toContain("sk-kc-N3w9xTqL2vR8mZ4pB7cY1dF6");
  expect(dialog).toContain("Copy it now, it won't be shown again.");
  await click(byText(".modal button", "Done"));
  await new Promise((r) => setTimeout(r, 10));
  expect(document.querySelector(".modal")).toBeNull();
  expect(document.body.innerHTML).not.toContain("sk-kc-N3w9xTqL2vR8mZ4pB7cY1dF6");
  expect(text()).toContain("sk-kc-N3w9…");
  expect(mock.state.calls.filter((c) => c === "GET /api/web/keys").length).toBe(2);
});

const submitNewKey = (name: string) => {
  (document.getElementById("key-name") as HTMLInputElement).value = name;
  document.getElementById("new-key-form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
};
const createBtn = () => document.querySelector('button[form="new-key-form"]') as HTMLButtonElement;
const posts = (mock: { state: { calls: string[] } }) => mock.state.calls.filter((c) => c === "POST /api/web/keys").length;

test("new key: one submit = one POST; Create key is disabled while pending, a second submit or click is ignored", async () => {
  let release!: () => void;
  const gate = new Promise<void>((r) => { release = r; });
  const mock = await open("/api-access", { createKey: () => gate.then(() => undefined) });
  await click(byText("button", "New key"));
  submitNewKey("Boti2");
  await new Promise((r) => setTimeout(r, 0));
  expect(posts(mock)).toBe(1);
  expect(createBtn().disabled).toBe(true);
  expect(createBtn().textContent).toContain("Creating");
  submitNewKey("Boti2"); // Enter again
  createBtn().click(); // and a click on the (disabled) button
  await new Promise((r) => setTimeout(r, 0));
  expect(posts(mock)).toBe(1);
  release();
  await new Promise((r) => setTimeout(r, 10));
  expect(posts(mock)).toBe(1);
  expect(document.querySelector(".modal")!.textContent).toContain("Key created");
});

test("new key: a name already in use answers 409 and shows an inline message; the button is enabled again", async () => {
  const mock = await open("/api-access");
  await click(byText("button", "New key"));
  submitNewKey("CI");
  await new Promise((r) => setTimeout(r, 10));
  expect(posts(mock)).toBe(1);
  expect(document.querySelector(".modal")!.textContent).toContain("You already have a key with this name.");
  expect(createBtn().disabled).toBe(false);
  expect((document.getElementById("key-name") as HTMLInputElement).value).toBe("CI");
});

test("keys list: revoked keys are not listed", async () => {
  await open("/api-access"); // the mock still serves a revoked key (an older server)
  expect(text()).toContain("laptop");
  expect(text()).not.toContain("old-desktop");
  expect(text()).not.toContain("Revoked");
});

test("revoke: confirm dialog first; Cancel changes nothing; Revoke deletes and the key leaves the list", async () => {
  const mock = await open("/api-access");
  const row = () => byText("tr", /^laptop/);
  await click(row()!.querySelector('[data-action="api-revoke"]'));
  const dialog = document.querySelector(".modal")!;
  expect(dialog.textContent).toContain("Revoke key laptop?");
  expect(dialog.textContent).toContain("Tools using it stop working immediately.");
  expect(mock.state.calls.some((c) => c.startsWith("DELETE"))).toBe(false);
  // a double click on Revoke: its 2nd click lands on the backdrop and must not close the dialog
  document.querySelector(".overlay")!.dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 2 }));
  expect(document.querySelector(".modal")).not.toBeNull();
  await click(byText(".modal button", "Cancel"));
  expect(document.querySelector(".modal")).toBeNull();
  expect(mock.state.calls.some((c) => c.startsWith("DELETE"))).toBe(false);

  await click(row()!.querySelector('[data-action="api-revoke"]'));
  await click(byText(".modal button", "Revoke key"));
  await new Promise((r) => setTimeout(r, 10));
  expect(mock.state.calls.filter((c) => c === "DELETE /api/web/keys/k-1").length).toBe(1);
  expect(document.querySelector(".modal")).toBeNull();
  expect(text()).toContain("Key revoked");
  expect(row()).toBeNull();
  expect(text()).toContain("ci");
});

test("revoke: X401 failure keeps the key listed and says nothing changed", async () => {
  await open("/api-access", { revokeKey: () => ({ status: 502, body: { error: { type: "keyconnect_upstream", message: "LiteLLM 500" } } }) });
  const row = () => byText("tr", /^laptop/);
  await click(row()!.querySelector('[data-action="api-revoke"]'));
  await click(byText(".modal button", "Revoke key"));
  await new Promise((r) => setTimeout(r, 10));
  expect(text()).toContain("Could not revoke the key");
  expect(row()!.textContent).toContain("Active");
});

test("E417/E4012 OS detection: macOS both CPUs, Windows ARM64, Linux aarch64, phones and ChromeOS", () => {
  expect(detectOS("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15")).toBe("macos");
  expect(detectOS("Mozilla/5.0 (Windows NT 10.0; ARM64) AppleWebKit/537.36")).toBe("windows");
  expect(detectOS("Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36")).toBe("linux");
  expect(detectOS("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36")).toBeNull();
  expect(detectOS("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)")).toBeNull();
  expect(detectOS("Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) AppleWebKit/537.36")).toBeNull();
});

const ua = (s: string) => vi.spyOn(navigator, "userAgent", "get").mockReturnValue(s);

test("E417 Windows ARM64 gets the ARM64 installer with an x64 link; Linux aarch64 gets the arm64 AppImage; macOS Apple silicon with an Intel link", async () => {
  ua("Mozilla/5.0 (Windows NT 10.0; ARM64)");
  await open("/download");
  expect(byText("a", "Download for Windows")?.getAttribute("href")).toMatch(/^\/downloads\/0\.9\.0\/KeyConnect-Setup-0\.9\.0-arm64\.exe\?/);
  expect(byText("a", "Download the x64 installer")?.getAttribute("href")).toContain("KeyConnect-Setup-0.9.0-x64.exe");
  expect(text()).toContain("KeyConnect-0.9.0-arm64-portable@keyconnect.example.com.zip");
  ua("Mozilla/5.0 (X11; Linux aarch64)");
  await open("/download");
  expect(byText("a", "Download for Linux")?.getAttribute("href")).toContain("KeyConnect-0.9.0-arm64.AppImage");
  for (const f of ["keyconnect_0.9.0_arm64@keyconnect.example.com.deb", "KeyConnect-0.9.0-arm64@keyconnect.example.com.AppImage"]) expect(text()).toContain(f);
  ua("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)");
  await open("/download");
  expect(byText("a", "Download for macOS")?.getAttribute("href")).toContain("KeyConnect-0.9.0-arm64.dmg");  // Safari reports "Intel" on Apple silicon too
  expect(byText("a", "Download the Intel .dmg")?.getAttribute("href")).toContain("KeyConnect-0.9.0-x64.dmg");
});

test("the offered installer fits the processor; a server with only ARM files still offers one", async () => {
  const nav = (userAgent: string, architecture?: string) => ({ userAgent, userAgentData: architecture && { getHighEntropyValues: async () => ({ architecture }) } });
  expect(await detectArch(nav("X11; Linux x86_64", "arm") as any)).toBe("arm64"); // Chrome's fixed user agent
  expect(await detectArch(nav("X11; Linux aarch64") as any)).toBe("arm64");
  expect(await detectArch(nav("Windows NT 10.0", "x86") as any)).toBe("x64");
  expect(await detectArch(nav("Macintosh; Intel Mac OS X 10_15_7") as any)).toBeNull();
  const f = (os: string, format: string, arch: string) => ({ os, format, arch });
  const all = [f("macos", "dmg", "x64"), f("macos", "dmg", "arm64"), f("linux", "deb", "arm64"), f("linux", "AppImage", "x64"), f("linux", "AppImage", "arm64")];
  expect(pickInstaller(all, "macos", null)).toEqual(all[1]);
  expect(pickInstaller(all, "macos", "x64")).toEqual(all[0]);
  expect(pickInstaller(all, "linux", "arm64")).toEqual(all[4]);
  expect(pickInstaller([all[2]], "linux", "x64")).toEqual(all[2]);
  expect(pickInstaller(all, null, null)).toBeUndefined();
});

test("just signed up through an invite link: one welcome line with the next step, only then; on a phone it names a computer", async () => {
  ua("Mozilla/5.0 (X11; Linux x86_64)");
  await open("/download?welcome");
  expect(byText(".alert", /You're in platform\./)?.textContent).toContain("Next: get the desktop app.");
  await open("/download");
  expect(text()).not.toContain("You're in platform");
  ua("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)");
  await open("/download?welcome");
  expect(byText(".alert", /You're in platform\./)?.textContent).toContain("Next: open this page on your computer to get the desktop app.");
});

test("E4012 unsupported OS: no OS selected, note above the table, all 10 installers", async () => {
  ua("Mozilla/5.0 (Linux; Android 14; Pixel 8)");
  await open("/download");
  expect(document.querySelector('[data-action="dl-os"][aria-pressed="true"]')).toBeNull();
  expect(text()).toContain("not available for this device");
  const note = byText(".alert", /not available for this device/)!;
  const table = document.getElementById("all-downloads")!;
  expect(note.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(table.querySelectorAll("tbody tr").length).toBe(10);
});

test("Desktop app page: download, install, sign in; the saved name carries the server, the URL does not", async () => {
  ua("Mozilla/5.0 (X11; Linux x86_64)");
  await open("/download");
  const steps = () => [...document.querySelectorAll("ol.path > li h3")].map((h) => h.textContent);
  expect(steps()).toEqual(["1. Download", "2. Install", "3. Open and sign in"]);
  const main = byText("a", "Download for Linux")!;
  expect(main.getAttribute("download")).toBe("KeyConnect-0.9.0-x64@keyconnect.example.com.AppImage");
  expect(main.getAttribute("href")).not.toContain("@");
  expect(byText("ol.path > li", /Open and sign in/)!.querySelector("a")!.textContent).toContain("Open in app");
  expect(document.querySelector('#server-downloads a[download*="@"]')).toBeNull();
  await click(byText('[data-action="dl-os"]', "macOS"));
  expect(text()).toContain("drag KeyConnect to Applications");
  ua("Mozilla/5.0 (Linux; Android 14; Pixel 8)");
  await open("/download");
  expect(steps()).toEqual([]);
  expect(byText("a", "Open in app")).toBeNull(); // no app on a phone
  await click(byText('[data-action="dl-os"]', "macOS"));
  expect(steps()).toHaveLength(3);
  expect(byText("a", "Open in app")).toBeNull();
});

test("Linux: how to start the AppImage in one line, and the .deb as a second button; first where the browser says Debian or Ubuntu", async () => {
  ua("Mozilla/5.0 (X11; Linux x86_64)");
  await open("/download");
  expect(byText("ol.path > li", /Install/)!.textContent).toContain("right-click the file, choose Properties, allow it to run as a program");
  expect(byText("a.btn", "Download the .deb (Debian, Ubuntu)")?.getAttribute("href")).toContain("keyconnect_0.9.0_amd64.deb");
  ua("Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0");
  await open("/download");
  expect(byText("a.btn", "Download for Linux")?.getAttribute("href")).toContain("keyconnect_0.9.0_amd64.deb");
  expect(byText("a.btn", "Download the AppImage")?.getAttribute("href")).toContain("KeyConnect-0.9.0-x64.AppImage");
});

test("API access without a usable account in the group: No models yet and what to do", async () => {
  await open("/api-access", { access: { base_url: "https://kc.test.example/v1", key_prefix: "sk-kc-", chat_completions_families: [], has_models: false } });
  expect(byText(".alert", /No models yet/)!.textContent).toContain("Connect an account in the desktop app, or ask your group to share one.");
  await open("/api-access");
  expect(text()).not.toContain("No models yet");
});

test("E420 Open in app carries the server address and a short code of who is signed in here, no name, email or id", async () => {
  ua("Mozilla/5.0 (X11; Linux x86_64)");
  await open("/download", { access: { base_url: "https://kc.test.example/v1", key_prefix: "sk-kc-", chat_completions_families: [] } });
  expect(byText("a", "Open in app")?.getAttribute("href")).toBe("keyconnect://open?server=https://kc.test.example&who=447f82267460"); // the same vector in client/src-tauri/tests/rules.rs
});

test("no checksums, keys or verify commands on the page (they are in the docs)", async () => {
  await open("/download");
  expect(text()).not.toMatch(/SHA256SUMS|gpg|fingerprint|Verify your download/i);
});

test("Server section: bundle through a signed URL with its install line, offline image sets per CPU from the release", async () => {
  ua("Mozilla/5.0 (X11; Linux x86_64)");
  await open("/download");
  const panel = document.getElementById("server-downloads")!;
  expect(panel.textContent).toContain("Server");
  const links = [...panel.querySelectorAll("tbody a")].map((a) => a.getAttribute("href"));
  expect(links).toEqual([
    expect.stringMatching(/^\/downloads\/0\.9\.0\/keyconnect-server-0\.9\.0\.tar\.gz\?/),
    expect.stringContaining("/releases/download/v0.9.0/keyconnect-server-images-0.9.0-amd64.tar.gz"),
    expect.stringContaining("/releases/download/v0.9.0/keyconnect-server-images-0.9.0-arm64.tar.gz"),
  ]);
  expect(panel.querySelector(".copyable")).toBeNull(); // no commands: the bundle and the deploy guide have them
  expect(panel.textContent).not.toMatch(/tar -xzf|KEYCONNECT_/);
});

test("Server section absent when the release has no server files", async () => {
  await open("/download", { downloads: { ...DOWNLOADS, server: [] } });
  expect(document.getElementById("server-downloads")).toBeNull();
});

test("E421 Connect to this server: address, user and group, update line per OS", async () => {
  ua("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)");
  await open("/download");
  const panel = () => byText("section.panel", /Connect to this server/)!.textContent!.replace(/\s+/g, " ");
  expect(panel()).toContain("keyconnect.example.com");
  expect(panel()).toContain("Ana Lima · platform");
  const updates = () => byText("dt", "Updates")!.nextElementSibling!.textContent;
  expect(updates()).toBe("Automatic, from this server");
  await click(byText('[data-action="dl-os"]', "Linux"));
  expect(updates()).toBe("AppImage: Automatic, from this server. .deb: Download new versions from this page.");
});

test("pi tool snippet: package first, login + env, manual alternative, old-block note, no file edits", async () => {
  await open("/api-access", { access: { base_url: "https://kc.test.example/v1", key_prefix: "sk-kc-", chat_completions_families: ["Kimi"] } });
  const t = text();
  expect(t.indexOf("pi install npm:@blackbelt-technology/pi-keyconnect")).toBeGreaterThan(-1);
  expect(t.indexOf("pi install npm:@blackbelt-technology/pi-keyconnect")).toBeLessThan(t.indexOf("keyconnect-manual"));
  expect(t).toContain('/login keyconnect → "KeyConnect"');
  expect(t).toContain("https://kc.test.example/v1");
  expect(t).toContain("Or set KEYCONNECT_BASE_URL and KEYCONNECT_API_KEY instead.");
  expect(t).toContain("export KEYCONNECT_BASE_URL=https://kc.test.example/v1");
  for (const w of ["dashboard", "keyconnect.json", "Add key", "Providers"]) expect(t).not.toContain(w);
  expect(t).toContain("Use only one of them");
  expect(t).toContain("~/.pi/agent/models.json");
  expect(t).toContain("Use chat completions for Kimi.");
  expect(t).toContain("Using the KeyConnect pi package? Remove an older keyconnect entry from models.json (it clashes with the package's keyconnect provider) and start a new conversation after switching.");
  expect(t).toContain("unless you use the KeyConnect pi package");
  expect(t).toContain("KeyConnect never edits files on your computer.");
  expect(document.querySelectorAll("pre.code").length).toBe(3);
});
